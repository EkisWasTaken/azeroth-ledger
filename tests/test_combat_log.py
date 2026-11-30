"""The Windows app reading WoW Forever combat log files. The log lines follow the layout seen in a Forever 1.60.1 beta log.

Run from the Azeroth Ledger folder:  python -m unittest discover tests
Needs Windows and a built site/AzerothLedger.exe; skipped otherwise.
"""

import json
import re
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "site" / "AzerothLedger.exe"

ME = "Player-4700-00000A01"
ME2 = "Player-4700-00000A02"
OTHER = "Player-4700-00000B01"
WOLF = "Creature-0-4621-0-116-525-00003C82EE"
HEADER = "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,0,BUILD_VERSION,1.60.1,PROJECT_ID,18"
DAY = "2026-11-05"


def me(guid=ME, name="John Smith-PvE-"):
    return f'{guid},"{name}",0x511,0x80000000'


def other(guid=OTHER, name="Eve Lind-PvE-"):
    return f'{guid},"{name}",0x518,0x80000000'


def wolf():
    return f'{WOLF},"Mangy Wolf",0x10a48,0x80000000'


def nobody():
    return "0000000000000000,nil,0x80000000,0x80000000"


def block(guid=ME):
    return f"{guid},0000000000000000,497,497,345,0,492,0,0,0,0,621,621,0,-9253.20,446.55,1429,2.5477,10"


def line(body, second=0):
    return f"11/5/2026 20:00:{second:02d}.000+1  {body}"


SAVE = f"""
FunStatsDB = {{
	["id"] = "acct",
	["secret"] = "0123456789abcdef0123456789abcdef-test-only",
	["chars"] = {{
		["John Smith-PvE"] = {{
			["guid"] = "{ME}",
			["name"] = "John Smith",
			["realm"] = "PvE",
			["game"] = {{ ["version"] = "1.60.1", ["toc"] = 16001 }},
			["days"] = {{
				["{DAY}"] = {{ ["dmg"] = 5000, ["heal"] = 1, ["kb"] = 99, ["played"] = 600 }},
			}},
			["kills"] = {{ ["Mangy Wolf"] = 99, ["Old Boar"] = 3 }},
			["spellDmg"] = {{ ["Fireball"] = 9000 }},
			["best"] = {{}},
		}},
	}},
}}
"""

STANDARD = [
    line(HEADER),
    line(f"SWING_DAMAGE,{me()},{wolf()},{block()},67,70,-1,1,0,0,0,nil,nil,nil"),
    line(f"SWING_DAMAGE_LANDED,{me()},{wolf()},{block(WOLF)},67,70,-1,1,0,0,0,nil,nil,nil"),
    line(f'SPELL_DAMAGE,{me()},{wolf()},145,"Fireball",0x4,{block(WOLF)},115,180,20,4,0,0,0,1,nil,nil,ST', 1),
    line(f"SWING_MISSED,{me()},{wolf()},MISS,nil", 2),
    line(f"SWING_MISSED,{wolf()},{me()},DODGE,nil", 3),
    line(f'SPELL_MISSED,{wolf()},{me()},13322,"Frostbolt",0x10,RESIST,nil,ST', 3),
    line(f"SWING_DAMAGE,{wolf()},{me()},{block(WOLF)},30,30,-1,1,0,0,0,nil,nil,nil", 4),
    line(f'SPELL_HEAL,{me()},{me()},2061,"Flash Heal",0x2,{block()},100,100,25,0,nil', 5),
    line(f'SPELL_HEAL,{other()},{me()},139,"Renew",0x2,{block(OTHER)},40,40,0,0,nil', 5),
    line(f'SPELL_CAST_SUCCESS,{me()},{nobody()},8690,"Hearthstone",0x8,{block()}', 6),
    line(f"ENVIRONMENTAL_DAMAGE,{nobody()},{me()},{block()},Falling,19,19,0,1,0,0,0,nil,nil,nil", 7),
    line(f"PARTY_KILL,{me()},{wolf()},0", 8),
    # Everyone else nearby stays out of it.
    line(f"SWING_DAMAGE,{other()},{wolf()},{block(OTHER)},999,999,-1,1,0,0,0,nil,nil,nil", 9),
    line(f"PARTY_KILL,{other()},{wolf()},0", 9),
]


@unittest.skipUnless(os.name == "nt" and EXE.exists(), "needs Windows and a built app")
class CombatLog(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.logs = self.dir / "Logs"
        self.logs.mkdir()
        self.save = self.dir / "FunStats.lua"
        self.save.write_text(SAVE, encoding="utf-8")
        self.totals = self.dir / "totals.txt"
        self.addCleanup(shutil.rmtree, self.dir, True)

    def write(self, lines, name="WoWCombatLog-110526_200000.txt", mode="w"):
        with open(self.logs / name, mode, encoding="utf-8", newline="\r\n") as f:
            f.write("\n".join(lines) + "\n")

    def age(self, days, name="WoWCombatLog-110526_200000.txt"):
        then = time.time() - days * 86400
        os.utime(self.logs / name, (then, then))

    def run_app(self, *flags):
        out = subprocess.run([str(EXE), "--logs-dry-run", str(self.save), str(self.logs), str(self.totals), *flags],
                             capture_output=True, check=True, timeout=60).stdout.decode("utf-8")
        self.notes = [l for l in out.splitlines() if l.startswith("# ")]
        rows = [json.loads(l) for l in out.splitlines() if l.strip() and not l.startswith("# ")]
        return rows[0]["data"]

    def test_reads_own_stats_and_ignores_everyone_else(self):
        self.write(STANDARD)
        d = self.run_app()
        day = d["days"][DAY]
        self.assertEqual(day["hits"], 2)  # the LANDED copy and Eve's 999 don't count
        self.assertEqual(day["crits"], 1)
        self.assertEqual(day["overkill"], 20)
        self.assertEqual(day["maxHit"], 115)
        self.assertEqual(day["maxHitSpell"], "Fireball")
        self.assertEqual(day["maxHitTarget"], "Mangy Wolf")
        self.assertEqual((day["whiffs"], day["dodges"], day["resists"]), (1, 1, 1))
        self.assertEqual(day["taken"], 49)
        self.assertEqual(day["fallDmg"], 19)
        self.assertEqual(day["overheal"], 25)
        self.assertEqual(day["healedBy"], 40)
        self.assertEqual(d["healers"]["Eve Lind"], 40)
        self.assertEqual((day["casts"], day["hearth"]), (1, 1))
        self.assertEqual(d["casts"]["Hearthstone"], 1)
        self.assertEqual(d["best"]["hit"]["amt"], 115)
        self.assertEqual(d["best"]["hit"]["target"], "Mangy Wolf")
        self.assertIs(d["best"]["hit"]["crit"], True)
        self.assertEqual(d["best"]["heal"]["amt"], 75)
        self.assertEqual(d["best"]["hit"]["t"], 1793905201)

    def test_higher_number_wins_and_exact_kills_replace_the_estimate(self):
        self.write(STANDARD)
        d = self.run_app()
        day = d["days"][DAY]
        self.assertEqual(day["dmg"], 5000)  # the meter's total is higher than this short log
        self.assertEqual(day["heal"], 75)  # the log's is higher here
        self.assertEqual(day["played"], 600)
        self.assertEqual(day["kb"], 1)  # exact, not the estimated 99
        self.assertEqual(d["kills"]["Mangy Wolf"], 1)
        self.assertEqual(d["kills"]["Old Boar"], 3)  # from a day the log doesn't cover
        self.assertEqual(d["spellDmg"]["Fireball"], 9000)
        self.assertEqual(d["spellDmg"]["Melee"], 67)

    def test_kills_by_name_are_mobs_not_players_or_their_totems(self):
        # Live: Stefan Slime's kills held enemy players and their Earthgrab Totems and Healing Wards from battlegrounds
        foe = 'Player-4700-00000C01,"Gank-Alot-PvP-EU",0x548,0x80000000'
        totem = 'Creature-0-4700-0-1-2-0000000001,"Earthgrab Totem",0x2148,0x80000000'
        self.write(STANDARD + [
            line(f"PARTY_KILL,{me()},{foe},0", 10),
            line(f"PARTY_KILL,{me()},{totem},0", 11),
        ])
        d = self.run_app()
        self.assertEqual((d["days"][DAY]["kb"], d["days"][DAY]["hk"]), (2, 1))  # the wolf and the player, not the totem
        self.assertNotIn("Gank Alot", d["kills"])
        self.assertNotIn("Earthgrab Totem", d["kills"])
        self.assertEqual([k["name"] for k in d["pvpKills"]], ["Gank Alot"])

    def test_pet_damage_is_named_apart(self):
        pet = 'Pet-0-4621-0-116-299-0100000001,"Wolf",0x1111,0x80000000'
        self.write(STANDARD + [line(f"SWING_DAMAGE,{pet},{wolf()},{block(WOLF)},40,40,-1,1,0,0,0,nil,nil,nil", 10)])
        d = self.run_app()
        self.assertEqual(d["spellDmg"]["Melee"], 67)
        self.assertEqual(d["spellDmg"]["Melee (pet)"], 40)

    def test_reading_twice_counts_nothing_twice(self):
        self.write(STANDARD)
        first = self.run_app()
        second = self.run_app()
        self.assertEqual(first, second)

    def test_only_new_lines_are_added(self):
        self.write(STANDARD)
        self.run_app()
        self.write([line(f"SWING_DAMAGE,{me()},{wolf()},{block()},10,10,-1,1,0,0,0,nil,nil,nil", 30)], mode="a")
        self.assertEqual(self.run_app()["days"][DAY]["hits"], 3)

    def test_half_written_line_waits_for_the_rest(self):
        self.write(STANDARD)
        whole = line(f"SWING_DAMAGE,{me()},{wolf()},{block()},10,10,-1,1,0,0,0,nil,nil,nil", 30)
        with open(self.logs / "WoWCombatLog-110526_200000.txt", "a", encoding="utf-8", newline="") as f:
            f.write(whole[:40])
        self.assertEqual(self.run_app()["days"][DAY]["hits"], 2)
        with open(self.logs / "WoWCombatLog-110526_200000.txt", "a", encoding="utf-8", newline="") as f:
            f.write(whole[40:] + "\r\n")
        self.assertEqual(self.run_app()["days"][DAY]["hits"], 3)

    def test_lines_longer_than_a_read_chunk_keep_the_position_right(self):
        long_name = "X" * 70000  # bigger than the app's 64 KB read buffer
        self.write(STANDARD + [line(f'SPELL_AURA_APPLIED,{me()},{wolf()},1,"{long_name}",0x1,DEBUFF', 20),
                               line(f"SWING_DAMAGE,{me()},{wolf()},{block()},10,10,-1,1,0,0,0,nil,nil,nil", 21)])
        self.assertEqual(self.run_app()["days"][DAY]["hits"], 3)
        self.assertEqual(self.run_app()["days"][DAY]["hits"], 3)

    def test_two_characters_in_one_file_stay_apart(self):
        self.write(STANDARD + [line(HEADER, 40), line(f"SWING_DAMAGE,{me(ME2, 'Anna Berg-PvE-')},{wolf()},{block(ME2)},500,500,-1,1,0,0,0,nil,nil,nil", 41)])
        day = self.run_app()["days"][DAY]
        self.assertEqual(day["hits"], 2)
        self.assertEqual(day["maxHit"], 115)

    def test_unknown_log_version_is_skipped_and_noted(self):
        self.write(["11/5/2026 20:00:00.000+1  COMBAT_LOG_VERSION,23,ADVANCED_LOG_ENABLED,0,BUILD_VERSION,1.60.1,PROJECT_ID,18"] + STANDARD[1:])
        d = self.run_app()
        self.assertNotIn("hits", d["days"][DAY])
        self.assertTrue(any("unknown combat log format" in n for n in self.notes), self.notes)

    def test_classic_log_is_skipped(self):
        self.write(["11/5/2026 20:00:00.000+1  COMBAT_LOG_VERSION,9,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,2.5.6,PROJECT_ID,5"] + STANDARD[1:])
        self.assertNotIn("hits", self.run_app()["days"][DAY])

    def test_changed_layout_is_refused_whole(self):
        # If Blizzard adds a field to the unit details, amounts would shift: nothing may reach the site.
        shifted = [line(HEADER)] + [line(f"SWING_DAMAGE,{me()},{wolf()},{block()},7,67,70,-1,1,0,0,0,nil,nil,nil", s) for s in range(20)]
        self.write(shifted)
        d = self.run_app()
        self.assertNotIn("hits", d["days"][DAY])
        self.assertTrue(any("didn't fit" in n for n in self.notes), self.notes)

    # ---- old logs

    def test_old_log_is_deleted_after_counting_and_its_stats_stay(self):
        self.write(STANDARD)
        self.age(15)
        d = self.run_app("--delete-old-logs")
        self.assertEqual(d["days"][DAY]["hits"], 2)
        self.assertEqual(list(self.logs.iterdir()), [])
        self.assertTrue(any("Deleted old combat log" in n for n in self.notes), self.notes)
        self.assertEqual(self.run_app()["days"][DAY]["hits"], 2)

    def test_restored_log_is_not_counted_twice(self):
        self.write(STANDARD)
        self.age(15)
        self.run_app("--delete-old-logs")
        self.write(STANDARD)
        self.assertEqual(self.run_app()["days"][DAY]["hits"], 2)

    def test_dry_run_only_says_what_it_would_delete(self):
        self.write(STANDARD)
        self.age(15)
        self.run_app()
        self.assertEqual(len(list(self.logs.iterdir())), 1)
        self.assertTrue(any("Would delete old combat log" in n for n in self.notes), self.notes)

    def test_recent_log_stays(self):
        self.write(STANDARD)
        self.age(13)
        self.run_app("--delete-old-logs")
        self.assertEqual(len(list(self.logs.iterdir())), 1)

    def test_logs_that_were_never_counted_stay(self):
        self.write(["11/5/2026 20:00:00.000+1  COMBAT_LOG_VERSION,23,ADVANCED_LOG_ENABLED,0,BUILD_VERSION,1.60.1,PROJECT_ID,18"] + STANDARD[1:], name="WoWCombatLog-1.txt")
        self.write([line(HEADER)] + [line(f"SWING_DAMAGE,{me()},{wolf()},{block()},7,67,70,-1,1,0,0,0,nil,nil,nil", s) for s in range(20)], name="WoWCombatLog-2.txt")
        self.age(30, "WoWCombatLog-1.txt")
        self.age(30, "WoWCombatLog-2.txt")
        self.run_app("--delete-old-logs")
        self.assertEqual(len(list(self.logs.iterdir())), 2)

    def test_players_with_logging_off_keep_their_logs(self):
        self.save.write_text(SAVE.replace('["id"] = "acct",', '["id"] = "acct",\n\t["logging"] = false,'), encoding="utf-8")
        self.write(STANDARD)
        self.age(30)
        self.run_app("--delete-old-logs")
        self.assertEqual(len(list(self.logs.iterdir())), 1)

    def test_other_files_in_the_folder_stay(self):
        self.write(STANDARD, name="WoWCombatLog.txt")
        (self.logs / "Client.log").write_text("x")
        self.age(30, "WoWCombatLog.txt")
        self.age(30, "Client.log")
        self.run_app("--delete-old-logs")
        self.assertEqual(len(list(self.logs.iterdir())), 2)

    def test_no_logs_and_no_guid_change_nothing(self):
        d = self.run_app()
        self.assertEqual(d["days"][DAY]["dmg"], 5000)
        self.assertNotIn("hits", d["days"][DAY])

    def test_classic_save_never_reads_logs(self):
        self.save.write_text(SAVE.replace('"1.60.1"', '"2.5.6"'), encoding="utf-8")
        self.write(STANDARD)
        self.assertNotIn("hits", self.run_app()["days"][DAY])
        self.assertFalse(self.totals.exists())

    def test_live_forever_player_names_drop_the_realm(self):
        live = other(name="Hjalle-Offside-PvP-EU")
        self.write(STANDARD + [line(f'SPELL_HEAL,{live},{me()},139,"Renew",0x2,{block(OTHER)},40,40,0,0,nil', 10)])
        healers = self.run_app()["healers"]
        self.assertEqual(healers["Hjalle Offside"], 40)
        self.assertEqual(healers["Eve Lind"], 40)  # the beta's "Eve Lind-PvE-" too

    def test_old_names_with_the_realm_are_folded_in(self):
        self.save.write_text(SAVE.replace('["kills"] = {', '["healers"] = { ["Hjalle Offside PvP"] = 7 }, ["kills"] = {'), encoding="utf-8")
        healers = self.run_app()["healers"]
        self.assertEqual(healers, {"Hjalle Offside": 7})

    def test_enemy_players_killed_or_helped_kill_are_named(self):
        foe = 'Player-4700-00000C01,"Gank-Alot-PvP-EU",0x548,0x80000000'
        foe2 = 'Player-4700-00000C02,"Stab-Bob-PvP-EU",0x548,0x80000000'
        far = 'Player-4700-00000C03,"Far-Away-PvP-EU",0x548,0x80000000'
        self.write(STANDARD + [
            line(f"SWING_DAMAGE,{me()},{foe},{block()},50,50,-1,1,0,0,0,nil,nil,nil", 10),
            line(f"PARTY_KILL,{me()},{foe},0", 11),  # my killing blow
            line(f"UNIT_DIED,{nobody()},{foe},0", 11),  # the same kill: once
            line(f"SWING_DAMAGE,{me()},{foe2},{block()},50,50,-1,1,0,0,0,nil,nil,nil", 12),
            line(f"UNIT_DIED,{nobody()},{foe2},0", 20),  # a friend finished them: still a kill I took part in
            line(f"UNIT_DIED,{nobody()},{far},0", 21),  # never touched by me
        ])
        kills = self.run_app()["pvpKills"]
        self.assertEqual([k["name"] for k in kills], ["Gank Alot", "Stab Bob"])
        self.assertEqual(self.run_app()["pvpKills"], kills)  # reading again adds nothing

    def test_enemy_players_killed_keep_where_they_fell(self):
        foe = 'Player-4700-00000C01,"Gank-Alot-PvP-EU",0x548,0x80000000'
        foe2 = 'Player-4700-00000C02,"Stab-Bob-PvP-EU",0x548,0x80000000'
        foe2_block = "Player-4700-00000C02,0000000000000000,300,900,0,0,100,0,0,0,0,0,0,0,-12471.68,120.15,1434,4.7882,38"
        self.write(STANDARD + [
            # a melee hit's unit details are mine (block()), a spell's are the target's
            line(f"SWING_DAMAGE,{me()},{foe},{block()},50,50,-1,1,0,0,0,nil,nil,nil", 10),
            line(f"UNIT_DIED,{nobody()},{foe},0", 11),
            line(f'SPELL_DAMAGE,{me()},{foe2},145,"Fireball",0x4,{foe2_block},300,180,20,4,0,0,0,nil,nil,nil,ST', 12),
            line(f"UNIT_DIED,{nobody()},{foe2},0", 13),
        ])
        kills = {k["name"]: k for k in self.run_app()["pvpKills"]}
        self.assertEqual((kills["Gank Alot"]["wx"], kills["Gank Alot"]["wy"], kills["Gank Alot"]["um"]), (-9253.2, 446.55, 1429))
        self.assertEqual((kills["Stab Bob"]["wx"], kills["Stab Bob"]["wy"], kills["Stab Bob"]["um"]), (-12471.68, 120.15, 1434))

    def test_kills_counted_before_get_their_place_from_the_logs_still_there(self):
        foe = 'Player-4700-00000C01,"Gank-Alot-PvP-EU",0x548,0x80000000'
        self.write(STANDARD + [line(f"SWING_DAMAGE,{me()},{foe},{block()},50,50,-1,1,0,0,0,nil,nil,nil", 10),
                               line(f"UNIT_DIED,{nobody()},{foe},0", 11)])
        days = self.run_app()["days"]
        # pretend the totals came from 1.13.6: kills without a place, counted by rules 3
        text = self.totals.read_text(encoding="utf-8")
        text = re.sub(r'\["(wx|wy|um)"\]=[-\d.]+,?', "", text).replace('["killRules"]=4,', '["killRules"]=3,')
        self.totals.write_text(text, encoding="utf-8")
        d = self.run_app()
        kill = d["pvpKills"][0]
        self.assertEqual((kill["wx"], kill["wy"], kill["um"]), (-9253.2, 446.55, 1429))
        self.assertEqual(d["days"], days)  # read again for the places, nothing is counted twice

    def test_a_pets_last_hit_counts_once(self):
        pet = 'Pet-0-4621-0-116-299-0100000001,"Kitty",0x1111,0x80000000'
        foe = 'Player-4700-00000C01,"Gank-Alot-PvP-EU",0x548,0x80000000'
        boar = 'Creature-0-4621-0-116-113-00003C82EF,"Old Boar",0x10a48,0x80000000'
        self.write(STANDARD + [
            line(f"SWING_DAMAGE,{pet},{foe},{block(OTHER)},80,80,12,1,0,0,0,nil,nil,nil", 20),  # lethal (overkill 12), no PARTY_KILL on Forever
            line(f"UNIT_DIED,{nobody()},{foe},0", 20),
            line(f"SWING_DAMAGE,{pet},{boar},{block(OTHER)},30,30,0,1,0,0,0,nil,nil,nil", 21),  # overkill 0: exactly lethal
            line(f"UNIT_DIED,{nobody()},{boar},0", 21),
        ])
        d = self.run_app()
        day = d["days"][DAY]
        self.assertEqual(day["kb"], 3)  # the wolf once (lethal Fireball and PARTY_KILL), the boar, the player
        self.assertEqual(day["hk"], 1)
        self.assertEqual(d["kills"]["Old Boar"], 1)  # the log's exact count replaces the save's estimate
        self.assertEqual([k["name"] for k in d["pvpKills"]], ["Gank Alot"])

    def test_old_totals_get_the_missed_pet_kills_once(self):
        pet = 'Pet-0-4621-0-116-299-0100000001,"Kitty",0x1111,0x80000000'
        foe = 'Player-4700-00000C01,"Gank-Alot-PvP-EU",0x548,0x80000000'
        self.write(STANDARD + [line(f"SWING_DAMAGE,{pet},{foe},{block(OTHER)},80,80,12,1,0,0,0,nil,nil,nil", 20),
                               line(f"UNIT_DIED,{nobody()},{foe},0", 20)])
        self.run_app()
        # pretend the totals came from 1.13.3: its rules counted 1 kill, and it had no pet recount yet
        text = self.totals.read_text(encoding="utf-8")
        self.assertIn('["killRules"]=4', text)
        self.assertIn('["kb"]=2,', text)
        text = text.replace('["killRules"]=4,' + chr(10), "").replace('["kb"]=2,', '["kb"]=1,').replace('["hk"]=1,', "")
        self.totals.write_text(text, encoding="utf-8")
        day = self.run_app()["days"][DAY]
        self.assertEqual((day["kb"], day["hk"]), (2, 1))
        day = self.run_app()["days"][DAY]
        self.assertEqual((day["kb"], day["hk"]), (2, 1))  # and never again

    def test_someone_elses_kill_is_not_mine_even_with_a_lethal_hit(self):
        pet = 'Pet-0-4621-0-116-299-0100000001,"Kitty",0x1111,0x80000000'
        mate = 'Player-4700-00000B02,"Ann-Ek-PvP-EU",0x512,0x80000000'
        foe = 'Player-4700-00000C01,"Gank-Alot-PvP-EU",0x548,0x80000000'
        self.write(STANDARD + [
            # two lethal hits in the same instant: the game gives the kill to Ann
            line(f"SWING_DAMAGE,{mate},{foe},{block(OTHER)},90,90,40,1,0,0,0,nil,nil,nil", 20),
            line(f"SWING_DAMAGE,{pet},{foe},{block(OTHER)},80,80,80,1,0,0,0,nil,nil,nil", 20),
            line(f"PARTY_KILL,{mate},{foe},0", 20),
            line(f"UNIT_DIED,{nobody()},{foe},0", 20),
        ])
        day = self.run_app()["days"][DAY]
        self.assertEqual(day["kb"], 1)  # only the wolf
        self.assertNotIn("hk", day)

    def test_feign_death_is_no_kill(self):
        hunter = 'Player-4700-00000C04,"Sly-Fox-PvP-EU",0x548,0x80000000'
        self.write(STANDARD + [
            line(f"SWING_DAMAGE,{me()},{hunter},{block()},50,50,-1,1,0,0,0,nil,nil,nil", 20),
            line(f'SPELL_CAST_SUCCESS,{hunter},{nobody()},5384,"Feign Death",0x1,{block("Player-4700-00000C04")}', 21),
            line(f"UNIT_DIED,{nobody()},{hunter},0", 21),
        ])
        self.assertNotIn("pvpKills", self.run_app())

    def test_kills_counted_by_the_1_13_4_rules_are_corrected_once(self):
        pet = 'Pet-0-4621-0-116-299-0100000001,"Kitty",0x1111,0x80000000'
        mate = 'Player-4700-00000B02,"Ann-Ek-PvP-EU",0x512,0x80000000'
        foe = 'Player-4700-00000C01,"Gank-Alot-PvP-EU",0x548,0x80000000'
        self.write(STANDARD + [
            line(f"SWING_DAMAGE,{mate},{foe},{block(OTHER)},90,90,40,1,0,0,0,nil,nil,nil", 20),
            line(f"SWING_DAMAGE,{pet},{foe},{block(OTHER)},80,80,80,1,0,0,0,nil,nil,nil", 20),
            line(f"PARTY_KILL,{mate},{foe},0", 20),
            line(f"UNIT_DIED,{nobody()},{foe},0", 20),
        ])
        self.run_app()
        # pretend 1.13.4 made these totals: it also counted the pet's hit
        text = self.totals.read_text(encoding="utf-8")
        self.assertIn('["killRules"]=4', text)
        text = text.replace('["killRules"]=4,', '["petKills"]=true,').replace('["kb"]=1,', '["kb"]=2,["hk"]=1,')
        self.totals.write_text(text, encoding="utf-8")
        for _ in range(2):  # taken back once, never again
            day = self.run_app()["days"][DAY]
            self.assertEqual(day["kb"], 1)
            self.assertEqual(day.get("hk", 0), 0)


if __name__ == "__main__":
    unittest.main()
