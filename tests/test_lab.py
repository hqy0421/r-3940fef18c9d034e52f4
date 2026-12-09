import unittest
from lab.catalog import laboratory_catalog, scene_recipe
from lab.plan import issue_ticket, make_plan
from lab.policy import allowed_value, read_budget


class PlanTests(unittest.TestCase):
    def test_all_scenes_and_builds(self):
        catalog = laboratory_catalog()
        self.assertEqual(len(catalog["scenes"]), 3)
        self.assertEqual(len(catalog["builds"]), 2)
        for scene in catalog["scenes"]:
            plan = make_plan({"scene": scene["key"], "size": 3000, "seed": 9})
            self.assertEqual(plan["scenes"], [scene["key"]])
            recipe = scene_recipe({"scene": scene["key"], "size": 3000, "seed": 9})
            self.assertEqual(plan["recipes"][scene["key"]], recipe)
            self.assertEqual(plan["recipes"][scene["key"]]["operation"], scene["operation"])

    def test_release_plan_covers_both_scenes_by_default(self):
        plan = make_plan({})
        self.assertEqual(plan["scenes"], ["dispatch", "exceptions"])
        self.assertEqual(set(plan["recipes"]), {"dispatch", "exceptions"})
        sizes = {recipe["size"] for recipe in plan["recipes"].values()}
        seeds = {recipe["seed"] for recipe in plan["recipes"].values()}
        self.assertEqual(len(sizes), 1)
        self.assertEqual(len(seeds), 1)

    def test_scene_selection_rules(self):
        for options in (
            {"scene": "dispatch", "scenes": ["dispatch"]},
            {"scenes": []},
            {"scenes": ["dispatch", "dispatch"]},
            {"scenes": ["dispatch", "nowhere"]},
            {"scenes": "dispatch"},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                make_plan(options)

    def test_configuration_rules(self):
        for options in (
            {"size": True}, {"size": 10}, {"minimum": 4, "attempt_limit": 7},
            {"reference": "indexed"}, {"candidate": "anything"}, {"scene": "anything"},
            {"budget": {"elapsed": {"relative": float("inf")}}},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                make_plan(options)

    def test_zero_reference_and_absolute_drift(self):
        rule = read_budget({"elapsed": {"absolute": 4, "relative": 25}})["elapsed"]
        self.assertEqual(allowed_value(0, rule), 4)
        self.assertEqual(allowed_value(100, rule), 129)

    def test_ticket_has_scene_recipe_and_arm(self):
        plan = make_plan({"scene": "exceptions"})
        ticket = issue_ticket(plan, "exceptions", "candidate", 3, 500)
        self.assertEqual(ticket["round"], 2)
        self.assertEqual(ticket["build"], "indexed")
        self.assertEqual(ticket["recipe"]["region"], "west")
        self.assertEqual(ticket["expires"], 535)

    def test_ticket_requires_a_planned_scene(self):
        plan = make_plan({"scene": "dispatch"})
        with self.assertRaises(ValueError):
            issue_ticket(plan, "exceptions", "candidate", 0, 500)
