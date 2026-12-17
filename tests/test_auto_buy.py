"""Auto-acquisto dei consigliati (opzioni ESC) e acquisti da KO."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine.content import load_map, load_pokemon_def
from engine.match import Match
from engine.vec import Vec2
from engine.world import World
from net import protocol as P
from sim.commands import AutoBuyCommand, BuyItemCommand
from sim.simulation import Simulation

import config

TOTO = load_pokemon_def(os.path.join(ROOT, "data", "pokemon", "totodile.json"))


class TestAutoBuy(unittest.TestCase):
    def setUp(self):
        md = load_map(os.path.join(ROOT, "data", "maps", "map_3v3.json"))
        self.world = World(md.grid)
        self.match = Match(self.world, md)
        self.match._wave_timer = 1e9
        self.match.time = 100.0
        sp = md.spawns["team0"]
        self.base = Vec2(sp[0] + 0.5, sp[1] + 0.5)
        d = TOTO
        self.p = self.world.spawn_pokemon(pos=self.base, team=0, dex=d.dex, name=d.name,
                                          color=(0, 0, 0), speed=3.5, types=d.types,
                                          base_stats=d.base_stats, moves=d.moves,
                                          evolutions=d.evolutions, attack_range=d.attack_range,
                                          passive=d.passive, rec_items=d.recommended_items)
        self.p.spawn_pos = Vec2(self.base.x, self.base.y)
        self.cat = self.match.item_catalog
        self.sim = Simulation(self.world, config.TICK_DT, match=self.match)

    def shop_ticks(self, seconds=5.0):
        dt = 0.05
        for _ in range(int(seconds / dt)):
            self.match._update_bot_shop(dt)

    def far_away(self):
        self.p.pos = Vec2(self.base.x + config.SHOP_RANGE + 20, self.base.y)

    def first_target(self):
        return next(i for i in self.p.rec_items
                    if self.cat.get(i) and self.match._item_buy_ok(self.p, i))

    # --- auto-acquisto ----------------------------------------------------------------
    def test_off_by_default(self):
        self.assertFalse(self.p.auto_buy)
        self.p.gold = 99999
        self.shop_ticks()
        self.assertEqual(self.p.items, [])

    def test_buys_recommended_line_in_base(self):
        self.sim.queue_command(AutoBuyCommand(seq=1, entity_id=self.p.id, on=True))
        self.sim._apply(self.sim._pending.pop())
        self.assertTrue(self.p.auto_buy)
        target = self.first_target()
        self.p.gold = 99999
        self.shop_ticks()
        self.assertIn(target, self.p.items)

    def test_builds_from_components_with_little_gold(self):
        self.match.set_auto_buy(self.p, True)
        target = next(i for i in self.cat.completed_ids
                      if len(self.cat.get(i).build_from) >= 2 and not self.cat.get(i).group)
        self.p.rec_items = [target]
        price = self.cat.effective_price(target, [])
        self.p.gold = price - 1          # non basta per il completo: compra un pezzo
        self.shop_ticks()
        self.assertTrue(self.p.items)
        self.assertNotIn(target, self.p.items)
        self.assertLess(self.p.gold, price - 1)
        self.p.gold += 99999             # poi l'oro arriva: completa l'oggetto finale
        self.shop_ticks()
        self.assertEqual(self.p.items, [target])

    def test_not_away_from_base(self):
        self.match.set_auto_buy(self.p, True)
        self.far_away()
        self.p.gold = 99999
        self.shop_ticks()
        self.assertEqual(self.p.items, [])

    def test_buys_while_dead(self):
        self.match.set_auto_buy(self.p, True)
        self.far_away()
        self.p.alive = False
        self.p.respawn_timer = 30.0
        self.p.gold = 99999
        self.shop_ticks()
        self.assertTrue(self.p.items)

    def test_bots_ignore_flag(self):
        self.p.is_bot = True
        self.match.set_auto_buy(self.p, True)
        self.assertFalse(self.p.auto_buy)

    # --- negozio da KO ----------------------------------------------------------------
    def test_manual_buy_and_sell_while_dead(self):
        self.far_away()
        self.p.gold = 99999
        self.assertFalse(self.match.shop_buy(self.p, "potion")
                         or self.match.shop_buy(self.p, self.first_target()))
        self.p.alive = False
        iid = self.first_target()
        self.sim.queue_command(BuyItemCommand(seq=2, entity_id=self.p.id, item_id=iid))
        self.sim.step()
        self.assertIn(iid, self.p.items)
        self.assertTrue(self.match.shop_sell(self.p, 0))
        self.assertEqual(self.p.items, [])

    def test_protocol_roundtrip(self):
        for on in (True, False):
            a = P.dec_action(P.enc_action(7, P.ACT_AUTOBUY, on=on))
            self.assertEqual((a["kind"], a["on"]), (P.ACT_AUTOBUY, on))


if __name__ == "__main__":
    unittest.main()
