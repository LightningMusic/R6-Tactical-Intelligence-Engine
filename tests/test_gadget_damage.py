"""
Gadget damage (roadmap step 9): a health drop no shot explains goes to the enemy whose gadget did it, by a trap sitting
at the victim or a charge used just before, and only when the amount fits what that gadget does.
"""
from integration import damage as D
from integration import gadget_damage as GD


def _ev(**kw):
    ev = {"users": ["Thorn_P", "Ash_P", "Kapkan_P", "Fuze_P", "Smoke_P", "Valk_P"],
          "team": {"Thorn_P": 1, "Kapkan_P": 1, "Smoke_P": 1, "Valk_P": 1, "Ash_P": 0, "Fuze_P": 0},
          "ops": {"Thorn_P": "THORN", "Kapkan_P": "KAPKAN", "Smoke_P": "SMOKE", "Valk_P": "VALKYRIE",
                  "Ash_P": "ASH", "Fuze_P": "FUZE"},
          "tracks": {"Ash_P": [(t, 10.0, 0.0, 5.0) for t in range(0, 230)],
                     "Thorn_P": [(t, 30.0, 0.0, 5.0) for t in range(0, 230)]},
          "gadgets": [], "uses": []}
    ev.update(kw)
    return ev


def test_a_trap_at_the_victim_belongs_to_its_owner():
    ev = _ev(gadgets=[{"t": 20.0, "x": 12.0, "y": 0.0, "z": 5.0, "who": "Thorn_P", "type": "Razorbloom Shell"}])
    assert GD.credit("Ash_P", 100, 20, ev) == ("Thorn_P", "Razorbloom Shell", "trap")


def test_a_trap_only_gets_the_damage_it_can_do():
    # Kapkan's device does about 62; a 5-point tick near it is something else
    ev = _ev(gadgets=[{"t": 20.0, "x": 11.0, "y": 0.0, "z": 5.0, "who": "Kapkan_P", "type": "Entry Denial Device"}])
    assert GD.credit("Ash_P", 100, 5, ev) is None
    assert GD.credit("Ash_P", 100, 62, ev) == ("Kapkan_P", "Entry Denial Device", "trap")


def test_a_trap_too_far_away_or_placed_later_gets_nothing():
    far = _ev(gadgets=[{"t": 20.0, "x": 40.0, "y": 0.0, "z": 5.0, "who": "Thorn_P", "type": "Razorbloom Shell"}])
    later = _ev(gadgets=[{"t": 150.0, "x": 11.0, "y": 0.0, "z": 5.0, "who": "Thorn_P", "type": "Razorbloom Shell"}])
    assert GD.credit("Ash_P", 100, 20, far) is None
    assert GD.credit("Ash_P", 100, 20, later) is None


def test_a_thrown_explosive_used_just_before_belongs_to_the_thrower():
    ev = _ev(uses=[(98, "Valk_P", "secondary")])            # Valkyrie carries C4 and impact grenades
    assert GD.credit("Ash_P", 100, 120, ev) == ("Valk_P", "Impact Grenade or Nitro Cell", "use")
    assert GD.credit("Ash_P", 110, 120, ev) is None         # ten seconds on, that charge is long gone
    assert GD.credit("Ash_P", 100, 5, ev) is None           # and a 5-point tick isn't an explosion


def test_fuzes_cluster_charge_lands_seconds_after_it_is_set():
    ev = _ev(uses=[(90, "Fuze_P", "ability")])
    assert GD.credit("Thorn_P", 101, 65, ev) == ("Fuze_P", "Cluster Charge", "use")
    assert GD.credit("Thorn_P", 101, 10, ev) is None


def test_an_unnamed_object_of_a_wire_carrier_stands_for_barbed_wire():
    ev = _ev(gadgets=[{"t": 10.0, "x": 11.0, "y": 0.0, "z": 5.0, "who": "Smoke_P", "type": "unidentified"}])
    assert GD.credit("Ash_P", 100, 5, ev) == ("Smoke_P", "Barbed Wire", "trap")
    assert GD.credit("Ash_P", 100, 40, ev) is None          # wire takes 5 a tick


def test_smokes_five_point_ticks_are_his_wire_not_his_gas():
    ev = _ev(uses=[(90, "Smoke_P", "ability")])
    assert GD.credit("Ash_P", 95, 15, ev) == ("Smoke_P", "Remote Gas Grenade", "use")
    assert GD.credit("Ash_P", 95, 5, ev) == ("Smoke_P", "Barbed Wire", "use")


def test_own_and_teammates_gadgets_are_not_credited_here():
    # friendly fire is roadmap step 10
    ev = _ev(uses=[(98, "Fuze_P", "ability")])
    assert GD.credit("Ash_P", 101, 65, ev) is None


def test_attribution_credits_gadget_damage_apart_from_gun_damage():
    ev = _ev(gadgets=[{"t": 20.0, "x": 12.0, "y": 0.0, "z": 5.0, "who": "Thorn_P", "type": "Razorbloom Shell"}],
             feed=[], bursts=[], clock_ticks=200,
             health={0xF0000001: [(0, 100, 10), (100, 80, 500)]})
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"})
    thorn = out["players"]["Thorn_P"]
    assert thorn["gadget_damage"] == 20 and thorn["by_gadget"] == {"Razorbloom Shell": 20}
    assert thorn["damage"] == 0                              # damage a shot stays a measure of shooting
    assert out["damage_gadget"] == 20 and out["damage_attributed"] == 20


def test_the_trace_says_how_each_drop_was_credited():
    ev = _ev(gadgets=[{"t": 20.0, "x": 12.0, "y": 0.0, "z": 5.0, "who": "Thorn_P", "type": "Razorbloom Shell"}],
             feed=[], bursts=[], clock_ticks=200,
             health={0xF0000001: [(0, 100, 10), (100, 80, 500), (150, 70, 900)]})
    trace = []
    D.attribute_evidence(ev, {0xF0000001: "Ash_P"}, trace=trace)
    assert [(x["t"], x["how"], x["who"]) for x in trace] == [(100, "gadget", None), (150, "none", None)]


def test_a_team_kill_and_the_killers_hits_before_it_are_friendly_fire(monkeypatch):
    # 2026-12-22: the feed names a teammate killer, so the kill is theirs; stats.cc agreed 22 times of 23
    ev = _ev(feed=[(100, "Fuze_P", "Ash_P")], clock_ticks=200,
             bursts=[(95.6, "Fuze_P", 3, 7, 390), (99.6, "Fuze_P", 2, 7, 495)],
             health={0xF0000001: [(0, 100, 10), (96, 60, 400), (100, 0, 500)]})
    trace = []
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"}, trace=trace)
    assert [(x["t"], x["how"], x["who"]) for x in trace] == [(96, "team kill lead-up", "Fuze_P"), (100, "team kill", "Fuze_P")]
    fuze = out["players"]["Fuze_P"]
    assert fuze["friendly_damage"] == 100 and fuze["damage"] == 0     # never counted as damage to the enemy
    assert out["damage_friendly"] == 100

    monkeypatch.setattr(D, "TEAM_KILLS", False)
    trace = []
    D.attribute_evidence(ev, {0xF0000001: "Ash_P"}, trace=trace)
    assert [x["how"] for x in trace] == ["none", "none"]


def test_the_dying_players_last_hit_on_their_killer_is_theirs():
    # 2026-12-23: the loser's last shots are often missing from the ammo stream; 19 of 22 such credits right
    ev = _ev(feed=[(101, "Thorn_P", "Ash_P")], clock_ticks=200, bursts=[(60, "Ash_P", 3, 9, 100)],
             health={0xF0000002: [(0, 100, 10), (100, 70, 500)]})
    trace = []
    out = D.attribute_evidence(ev, {0xF0000002: "Thorn_P"}, trace=trace)
    assert [(x["how"], x["who"], x["gun"]) for x in trace] == [("dying shot", "Ash_P", True)]
    ash = out["players"]["Ash_P"]
    assert ash["damage"] == 30 and ash["hits"] == 1 and ash["weapons"][9]["damage"] == 30   # on the gun fired last
    assert out["damage_dying"] == 30


def test_the_dying_shot_needs_the_kill_right_after_and_an_enemy_victim():
    early = _ev(feed=[(101, "Thorn_P", "Ash_P")], clock_ticks=200, bursts=[],
                health={0xF0000002: [(0, 100, 10), (98, 70, 500)]})          # 3 s before the kill: not that
    mate = _ev(feed=[(101, "Thorn_P", "Kapkan_P")], clock_ticks=200, bursts=[],
               health={0xF0000002: [(0, 100, 10), (100, 70, 500)]})         # a team kill: Kapkan is no enemy of Thorn
    for ev in (early, mate):
        trace = []
        D.attribute_evidence(ev, {0xF0000002: "Thorn_P"}, trace=trace)
        assert [x["how"] for x in trace] == ["none"]


def test_facing_reads_whether_a_shooter_faced_the_victim():
    # Thorn_P at (30, 0) facing 180 degrees looks straight at Ash_P at (10, 0); facing 0 degrees looks away
    ev = _ev()
    ev["tracks"]["Thorn_P"] = [(t, 30.0, 0.0, 5.0, 180.0) for t in range(0, 230)]
    assert GD.facing(ev, "Thorn_P", "Ash_P", 100) is True
    ev["tracks"]["Thorn_P"] = [(t, 30.0, 0.0, 5.0, 0.0) for t in range(0, 230)]
    assert GD.facing(ev, "Thorn_P", "Ash_P", 100) is False
    ev["tracks"]["Thorn_P"] = [(t, 30.0, 0.0, 5.0, None) for t in range(0, 230)]
    assert GD.facing(ev, "Thorn_P", "Ash_P", 100) is None


def test_without_gadget_evidence_nothing_changes():
    ev = _ev(feed=[], bursts=[], clock_ticks=200, health={0xF0000001: [(0, 100, 10), (100, 80, 500)]})
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"})
    assert out["damage_attributed"] == 0 and out["damage_gadget"] == 0


def test_facing_is_read_when_the_shot_happened_not_when_it_was_written(monkeypatch):
    # 2026-12-24: the late stream is written about LATE_LAG s after the movement clock; Thorn_P turns away at 100
    ev = _ev()
    ev["tracks"]["Thorn_P"] = [(t, 30.0, 0.0, 5.0, 180.0 if t < 100 else 0.0) for t in range(0, 230)]
    assert GD.facing(ev, "Thorn_P", "Ash_P", 100) is True          # the shot written at 100 was fired at about 98.7
    monkeypatch.setattr(GD, "LATE_LAG", 0.0)
    assert GD.facing(ev, "Thorn_P", "Ash_P", 100) is False


def _mate_fire(drop, yaw=180.0, also=None):
    # Ash_P (10, 0) is hit at 100 with no enemy firing; teammate Fuze_P at (30, 0) fires then
    ev = _ev(feed=[], clock_ticks=200, bursts=[(100, "Fuze_P", 2, 7, 495)] + (also or []),
             health={0xF0000001: [(0, 100, 10), (100, 100 - drop, 500)]})
    ev["tracks"]["Fuze_P"] = [(t, 30.0, 0.0, 5.0, yaw) for t in range(0, 230)]
    trace = []
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"}, trace=trace)
    return out, trace


def test_a_teammate_firing_and_facing_the_victim_is_friendly_fire():
    # 9 of 9 right against stats.cc's labelled hits (18 matches)
    out, trace = _mate_fire(30)
    assert [(x["how"], x["who"]) for x in trace] == [("friendly", "Fuze_P")]
    assert out["players"]["Fuze_P"]["friendly_damage"] == 30 and out["players"]["Fuze_P"]["damage"] == 0
    assert out["damage_friendly"] == 30


def test_the_teammate_rule_needs_facing_and_a_drop_bigger_than_a_gadget_tick():
    for drop, yaw in ((30, 0.0), (5, 180.0), (15, 180.0), (6, 180.0)):
        _out, trace = _mate_fire(drop, yaw)
        assert [x["how"] for x in trace] == ["none"], (drop, yaw)


def _item(gadget, who, rest_t, x, t=None):
    return {"gadget": gadget, "who": who, "t": rest_t - 1 if t is None else t, "t_rest": rest_t,
            "x_rest": x, "y_rest": 0.0, "z_rest": 5.0}


def test_a_thrown_secondary_is_credited_to_the_item_that_landed_by_the_victim():
    # Valkyrie's Nitro came to rest 2 m from the Ash a moment before; the counter rule could only say "Impact or Nitro"
    ev = _ev(items=[_item("Nitro Cell", "Valk_P", 99.0, 12.0)], uses=[(98, "Valk_P", "secondary")])
    assert GD.credit("Ash_P", 100, 80, ev) == ("Valk_P", "Nitro Cell", "item")


def test_an_item_too_far_or_long_settled_is_not_the_explosion():
    far = _ev(items=[_item("Frag Grenade", "Valk_P", 99.0, 20.0)])
    old = _ev(items=[_item("Frag Grenade", "Valk_P", 60.0, 11.0)])
    assert GD.credit("Ash_P", 100, 80, far) is None
    assert GD.credit("Ash_P", 100, 80, old) is None


def test_a_wire_tick_goes_to_the_wire_even_while_someone_shoots():
    ev = _ev(items=[_item("Barbed Wire", "Smoke_P", 30.0, 11.0)], feed=[], clock_ticks=200,
             bursts=[(100, "Thorn_P", 3, 7, 495)], health={0xF0000001: [(0, 100, 10), (100, 95, 500)]})
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"})
    assert out["players"]["Smoke_P"]["by_gadget"] == {"Barbed Wire": 5}
    assert out["players"]["Thorn_P"]["damage"] == 0
    ev["items"] = [_item("Nitro Cell", "Smoke_P", 99.0, 11.0)]    # a Nitro stays with a shot right beside the drop
    ev["health"] = {0xF0000001: [(0, 100, 10), (100, 60, 500)]}
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"})
    assert out["players"]["Thorn_P"]["damage"] == 40 and not out["players"]["Smoke_P"]["by_gadget"]


def test_an_item_takes_a_drop_no_shot_sits_beside():
    # Thorn fired that second, but the health write is 4.5 KB from the shot in the stream: a bullet's sits beside it
    ev = _ev(items=[_item("Nitro Cell", "Smoke_P", 99.0, 11.0)], feed=[], clock_ticks=200,
             bursts=[(100, "Thorn_P", 3, 7, 495)], health={0xF0000001: [(0, 100, 10), (100, 60, 5000)]})
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"})
    assert out["players"]["Smoke_P"]["by_gadget"] == {"Nitro Cell": 40}
    assert out["players"]["Thorn_P"]["damage"] == 0


def test_a_kill_by_the_killers_own_item_is_a_gadget_kill():
    ev = _ev(items=[_item("Nitro Cell", "Valk_P", 99.0, 11.0)], feed=[(100, "Valk_P", "Ash_P")], clock_ticks=200,
             bursts=[], health={0xF0000001: [(0, 100, 10), (100, 0, 500)]})
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"})
    assert out["players"]["Valk_P"]["gadget_kills"] == {"Nitro Cell": 1}
    assert out["players"]["Valk_P"]["by_gadget"] == {"Nitro Cell": 100}
    ev["bursts"] = [(100, "Valk_P", 2, 7, 495)]                  # she shot him as it went off: the gun's kill
    out = D.attribute_evidence(ev, {0xF0000001: "Ash_P"})
    assert out["players"]["Valk_P"]["gadget_kills"] == {} and out["players"]["Valk_P"]["damage"] == 100


def test_own_sides_items_are_not_enemy_damage():
    ev = _ev(items=[_item("Frag Grenade", "Fuze_P", 99.0, 11.0)])
    assert GD.credit("Ash_P", 100, 80, ev) is None


def test_a_players_own_grenade_is_self_damage_and_a_teammates_is_friendly():
    mine = _ev(items=[_item("Impact Grenade", "Ash_P", 99.0, 11.0)], feed=[], clock_ticks=200, bursts=[],
               health={0xF0000001: [(0, 100, 10), (100, 80, 500)]})
    out = D.attribute_evidence(mine, {0xF0000001: "Ash_P"})
    assert out["players"]["Ash_P"]["self_damage"] == 20 and out["players"]["Ash_P"]["friendly_damage"] == 0
    mate = dict(mine, items=[_item("Frag Grenade", "Fuze_P", 99.0, 11.0)])
    out = D.attribute_evidence(mate, {0xF0000001: "Ash_P"})
    assert out["players"]["Fuze_P"]["friendly_damage"] == 20
    wire = dict(mine, items=[_item("Barbed Wire", "Fuze_P", 30.0, 11.0)])   # your side's wire doesn't hurt you
    out = D.attribute_evidence(wire, {0xF0000001: "Ash_P"})
    assert out["players"].get("Fuze_P", {}).get("friendly_damage", 0) == 0


def _ability(gadget, who, rest_t, x):
    return dict(_item(gadget, who, rest_t, x), type_id="0x0")


def test_an_abilitys_own_object_at_the_victim_takes_its_damage():
    # 2026-12-28 (abilities a13): labelled ability hits 63 -> 98 of 145 right against stats.cc
    ev = _ev(abilities=[_ability("Razorbloom Shell", "Thorn_P", 99.6, 12.0)])
    assert GD.credit("Ash_P", 100, 20, ev) == ("Thorn_P", "Razorbloom Shell", "ability")
    assert GD.credit("Ash_P", 100, 5, ev) is None                    # a Razorbloom does at least 7
    far = _ev(abilities=[_ability("Razorbloom Shell", "Thorn_P", 99.6, 16.0)])
    assert GD.credit("Ash_P", 100, 20, far) is None


def test_an_abilitys_usual_amount_beats_a_nearer_one():
    # gas victims often stand nearer a Razorbloom; 15 is a gas tick, not a Razorbloom hit
    ev = _ev(abilities=[_ability("Razorbloom Shell", "Thorn_P", 50.0, 11.0),
                        _ability("Remote Gas Grenade", "Smoke_P", 50.0, 14.0)])
    assert GD.credit("Ash_P", 100, 15, ev) == ("Smoke_P", "Remote Gas Grenade", "ability")
    assert GD.credit("Ash_P", 100, 20, ev) == ("Thorn_P", "Razorbloom Shell", "ability")


def test_a_secondary_item_still_comes_before_an_ability():
    ev = _ev(items=[_item("Nitro Cell", "Valk_P", 99.0, 12.0)],
             abilities=[_ability("Razorbloom Shell", "Thorn_P", 99.6, 11.0)])
    assert GD.credit("Ash_P", 100, 80, ev) == ("Valk_P", "Nitro Cell", "item")


def test_a_dying_shot_is_not_given_to_an_ability():
    ev = _ev(abilities=[_ability("Razorbloom Shell", "Ash_P", 50.0, 31.0)], feed=[(101, "Thorn_P", "Fuze_P")],
             clock_ticks=200, bursts=[(60, "Fuze_P", 3, 9, 100)], health={0xF0000002: [(0, 100, 10), (100, 73, 500)]})
    ev["team"] = dict(ev["team"], Ash_P=1)                          # an ability on Thorn's own side can't hurt her
    trace = []
    D.attribute_evidence(ev, {0xF0000002: "Thorn_P"}, trace=trace)
    assert [(x["how"], x["who"]) for x in trace] == [("dying shot", "Fuze_P")]


def test_an_ability_takes_a_drop_from_a_shooter_only_when_no_shot_sits_beside_it():
    base = dict(abilities=[_ability("Razorbloom Shell", "Thorn_P", 99.6, 11.0)], feed=[], clock_ticks=200,
                bursts=[(100, "Kapkan_P", 3, 7, 495)])
    tied = _ev(health={0xF0000001: [(0, 100, 10), (100, 80, 500)]}, **base)
    loose = _ev(health={0xF0000001: [(0, 100, 10), (100, 80, 5000)]}, **base)
    assert D.attribute_evidence(tied, {0xF0000001: "Ash_P"})["players"]["Kapkan_P"]["damage"] == 20
    out = D.attribute_evidence(loose, {0xF0000001: "Ash_P"})
    assert out["players"]["Thorn_P"]["by_gadget"] == {"Razorbloom Shell": 20}
    assert out["players"]["Kapkan_P"]["damage"] == 0


def test_a_blast_mark_lets_a_bloom_take_a_drop_tied_to_a_shot():
    # 2026-12-28 (abilities a26-a30): a blast writes 0xFEBFF314 = 1 just before the health writes it causes; with it, a
    # Razorbloom that bloomed then takes the drop from a shooter whose shot sits beside it (ability hits 104 -> 110)
    base = dict(feed=[], clock_ticks=200, bursts=[(100, "Kapkan_P", 3, 7, 4995)],
                health={0xF0000001: [(0, 100, 10), (100, 80, 5000)]})
    bloom = [_ability("Razorbloom Shell", "Thorn_P", 99.6, 11.0)]
    marked = _ev(abilities=bloom, blasts=[4700], **base)
    out = D.attribute_evidence(marked, {0xF0000001: "Ash_P"})
    assert out["players"]["Thorn_P"]["by_gadget"] == {"Razorbloom Shell": 20}
    assert out["players"]["Kapkan_P"]["damage"] == 0
    for ev in (_ev(abilities=bloom, **base),                                         # no blast mark: the shooter's
               _ev(abilities=bloom, blasts=[3000], **base),                          # a mark too far back
               _ev(abilities=[_ability("Razorbloom Shell", "Thorn_P", 60.0, 11.0)], blasts=[4700], **base)):  # bloomed long before
        assert D.attribute_evidence(ev, {0xF0000001: "Ash_P"})["players"]["Kapkan_P"]["damage"] == 20
    nitro = _ev(items=[_item("Nitro Cell", "Valk_P", 99.6, 12.0)], blasts=[4700], **dict(base, health={
        0xF0000001: [(0, 100, 10), (100, 20, 5000)]}))
    assert D.attribute_evidence(nitro, {0xF0000001: "Ash_P"})["players"]["Valk_P"]["by_gadget"] == {"Nitro Cell": 80}


def test_blast_marks_reads_the_flag_records():
    rec = b"\x23" + (0xF0061010).to_bytes(4, "little") + b"\0\0\0\0" + GD.BLAST_FLAG + b"\x01\x01"
    off = b"\x23" + (0xF0061011).to_bytes(4, "little") + b"\0\0\0\0" + GD.BLAST_FLAG + b"\x01\x00"
    data = b"\x55" * 40 + rec + b"\x00" * 7 + off + GD.BLAST_FLAG + b"\x01\x01"
    assert GD.blast_marks(data) == [40 + 9]


def test_the_own_sides_gas_is_friendly_damage():
    ev = _ev(abilities=[_ability("Remote Gas Grenade", "Smoke_P", 90.0, 31.0)], feed=[], clock_ticks=200, bursts=[],
             health={0xF0000002: [(0, 100, 10), (100, 85, 500)]})
    out = D.attribute_evidence(ev, {0xF0000002: "Thorn_P"})
    assert out["players"]["Smoke_P"]["friendly_damage"] == 15 and out["damage_friendly"] == 15
    ev["abilities"] = [_ability("Razorbloom Shell", "Smoke_P", 90.0, 31.0)]   # a Razorbloom never hurts its own side
    assert D.attribute_evidence(ev, {0xF0000002: "Thorn_P"})["damage_friendly"] == 0


def test_without_abilities_switched_on_nothing_changes(monkeypatch):
    monkeypatch.setattr(GD, "ABILITIES", False)
    ev = _ev(abilities=[_ability("Razorbloom Shell", "Thorn_P", 99.6, 12.0)])
    assert GD.credit("Ash_P", 100, 20, ev) is None


def test_goyos_fire_goes_to_whoever_set_the_canister_off():
    # 2026-12-28 (abilities a16): stats.cc credits the fire to whoever shot or blew up the canister, 16 of 19 right
    can = _ability("Volcán Canister", "Smoke_P", 20.0, 12.0)              # a defender's canister by Ash_P (10, 0)
    ev = _ev(abilities=[can])
    assert GD.credit("Ash_P", 100, 14, ev) == ("Smoke_P", "Volcán Canister", "ability")   # nobody else: its Goyo
    assert GD.credit("Ash_P", 100, 20, ev) is None                         # not a fire tick
    ev = _ev(abilities=[can, _ability("Breaching Round", "Fuze_P", 97.0, 12.5)])   # an attacker's round at the canister
    assert GD.credit("Ash_P", 100, 14, ev) is None                         # not the enemy's damage...
    assert GD.own_item("Ash_P", 100, 14, ev) == ("Fuze_P", "Volcán Canister")        # ...friendly fire from Fuze
    ev = _ev(abilities=[can, _ability("Breaching Round", "Ash_P", 97.0, 12.5)])
    assert GD.own_item("Ash_P", 100, 14, ev) == ("Ash_P", "Volcán Canister")         # his own round: self damage
    old = _ev(abilities=[can, _ability("Breaching Round", "Fuze_P", 60.0, 12.5)])    # long before: Goyo's again
    assert GD.credit("Ash_P", 100, 14, old) == ("Smoke_P", "Volcán Canister", "ability")
