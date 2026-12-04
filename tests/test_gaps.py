"""Tests of the gap finder (gaps_*.py, the dashboard's Where to photograph page): the three lists, the impact
figures, what counts as a photograph, and reading positions. No network.

    python -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gaps_collect as collect  # noqa: E402
import gaps_jobs  # noqa: E402
import gaps_rank as rank  # noqa: E402


def rec(**kw):
    base = {"qid": "Q1", "label": "X", "p18": None, "enwiki": "X", "en_exists": True, "en_views": 0, "bn_views": 0,
            "lead_image": None, "photos": 0, "sitelinks": 1, "types": [], "area": "A", "dist_km": 0.1,
            "korikath": [], "korikath_new_for_en": []}
    base.update(kw)
    return base


K = [{"file": "A.jpg", "source": "in its Commons category"}]


class ListsTest(unittest.TestCase):
    def test_list1_is_items_without_p18_ranked_by_en_plus_bn_views(self):
        lists = rank.build_lists([
            rec(qid="Q1", label="low", en_views=100, bn_views=0),
            rec(qid="Q2", label="high", en_views=50, bn_views=500),
            rec(qid="Q3", label="has image", p18="A.jpg", en_views=9999),
        ])
        self.assertEqual([r["label"] for r in lists["list1"]], ["high", "low"])
        self.assertEqual(lists["list1"][0]["score_views_month"], 550)

    def test_list2_is_existing_english_articles_with_no_photograph(self):
        lists = rank.build_lists([
            rec(label="no photo", enwiki="A", photos=0, en_views=10),
            # The case that went wrong: only a logo at the top, but photos further down. Not a gap.
            rec(label="logo on top, photos below", enwiki="B", lead_image=None, photos=9, en_views=5000),
            rec(label="no article", enwiki=None, en_exists=False),
            rec(label="missing article", enwiki="C", en_exists=False),
        ])
        self.assertEqual([r["label"] for r in lists["list2"]], ["no photo"])

    def test_list3_is_one_or_two_photos(self):
        lists = rank.build_lists([
            rec(label="few", photos=1, en_views=5),
            rec(label="enough", photos=3, en_views=500),
            rec(label="none", photos=0, en_views=900),  # that one belongs in list 2
        ], {"few_photos": 3})
        self.assertEqual([r["label"] for r in lists["list3"]], ["few"])

    def test_list1_leaves_out_items_whose_articles_already_have_photos(self):
        lists = rank.build_lists([
            rec(qid="Q1", label="needs a photo", photos=0, en_views=10),
            rec(qid="Q2", label="English has photos", photos=4, en_views=900),
            rec(qid="Q3", label="Bangla has photos", photos=0, bn_photos=2, en_views=900),
        ])
        self.assertEqual([r["label"] for r in lists["list1"]], ["needs a photo"])

    def test_ties_on_views_go_to_more_sitelinks(self):
        lists = rank.build_lists([rec(qid="Q1", label="a", sitelinks=2, en_views=10),
                                  rec(qid="Q2", label="b", sitelinks=9, en_views=10)])
        self.assertEqual([r["label"] for r in lists["list1"]], ["b", "a"])

    def test_excluded_ended_and_wikimedia_pages_are_left_out(self):
        lists = rank.build_lists([
            rec(qid="Q1", label="event", excluded=True),
            rec(qid="Q2", label="demolished", ended=True),
            rec(qid="Q3", label="a list", types=["Q13406463"]),
            rec(qid="Q4", label="keep"),
        ])
        self.assertEqual([r["label"] for r in lists["list1"]], ["keep"])

    def test_limit(self):
        lists = rank.build_lists([rec(qid=f"Q{i}", label=str(i), en_views=i) for i in range(10)], {"limit": 3})
        self.assertEqual([r["label"] for r in lists["list1"]], ["9", "8", "7"])


class KorikathActionTest(unittest.TestCase):
    def test_every_row_is_shoot_when_suggestions_are_off(self):
        lists = rank.build_lists([rec(qid="Q1", label="x", en_views=60)])
        self.assertEqual(lists["list1"][0]["action"], "shoot")
        self.assertEqual(lists["list1"][0]["hint"], "New photo needed")
        self.assertEqual(lists["list1"][0]["views_day"], 2.0)

    def test_place_when_korikath_has_a_photo_otherwise_shoot(self):
        lists = rank.build_lists([rec(qid="Q1", label="has", korikath=K, en_views=2),
                                  rec(qid="Q2", label="none", en_views=1)], {"suggest_existing": True})
        rows = {r["label"]: r for r in lists["list1"]}
        self.assertEqual(rows["has"]["action"], "place")
        self.assertEqual(rows["has"]["korikath_files"], ["A.jpg"])
        self.assertEqual(rows["none"]["action"], "shoot")
        self.assertEqual(rows["none"]["korikath_files"], [])

    def test_article_lists_use_only_photos_not_already_in_the_article(self):
        # A Korikath photo already in the English article is a candidate for P18 but not for the article itself
        lists = rank.build_lists([rec(qid="Q1", label="x", korikath=K, korikath_new_for_en=[])],
                                 {"suggest_existing": True})
        self.assertEqual(lists["list1"][0]["action"], "place")
        self.assertEqual(lists["list2"][0]["action"], "shoot")

    def test_order_does_not_depend_on_korikath_photos(self):
        a = [rec(qid="Q1", label="a", en_views=5), rec(qid="Q2", label="b", en_views=9)]
        b = [rec(qid="Q1", label="a", en_views=5, korikath=K), rec(qid="Q2", label="b", en_views=9)]
        self.assertEqual([r["label"] for r in rank.build_lists(a)["list1"]],
                         [r["label"] for r in rank.build_lists(b)["list1"]])


class ImpactTest(unittest.TestCase):
    def test_counts_only_places_and_views_without_a_photograph(self):
        im = rank.impact([
            # English article has no photo: needs one, its English views count
            rec(qid="Q1", en_views=300, photos=0, dist_km=0.5),
            # no Wikidata image, but the English article has photos: an editor's job, not counted
            rec(qid="Q2", en_views=900, photos=5, dist_km=3),
            # has P18 and photos: not a gap
            rec(qid="Q3", p18="z.jpg", en_views=5000, photos=7),
            # has P18 but the English article has no photo: needs one
            rec(qid="Q4", p18="w.jpg", en_views=600, photos=0, dist_km=2),
            # left out (an event)
            rec(qid="Q5", en_views=9000, excluded=True),
        ])
        self.assertEqual(im["subjects"], 2)
        self.assertEqual(im["views_day"], 30)            # (300 + 600) a month / 30
        self.assertEqual(im["views_year"], 10950)
        self.assertEqual(im["near"], 1)                  # within the default 1 km
        self.assertEqual(im["p18_from_existing"], 1)
        self.assertEqual(im["top"][0]["qid"], "Q4")

    def test_bangla_without_photo_counts_and_with_photo_does_not(self):
        im = rank.impact([rec(qid="Q1", en_views=0, bnwiki="B", bn_exists=True, bn_views=90, bn_photos=0)])
        self.assertEqual(im["views_day"], 3)
        im = rank.impact([rec(qid="Q1", en_views=0, photos=0, bnwiki="B", bn_exists=True, bn_views=90, bn_photos=1)])
        self.assertEqual(im["views_day"], 0)


class PhotoTest(unittest.TestCase):
    def test_what_counts_as_a_photograph(self):
        for name in ("File:Curzon Hall.jpg", "File:BUET 35.JPEG", "File:Campus.png", "File:Old.tif"):
            self.assertTrue(collect.is_photo(name), name)
        for name in ("File:Dhaka University logo.svg", "File:BUET_LOGO.png", "File:Seal of Dhaka.png",
                     "File:Bangladesh location map.png", "File:Flag of Bangladesh.png", "File:Icon.gif"):
            self.assertFalse(collect.is_photo(name), name)


class CoordsTest(unittest.TestCase):
    def test_plain_and_google_maps(self):
        self.assertEqual(collect.parse_coords("23.7380, 90.4140"), (23.738, 90.414))
        self.assertEqual(collect.parse_coords("23.738 90.414"), (23.738, 90.414))
        self.assertEqual(collect.parse_coords(
            "https://www.google.com/maps/place/Shantinagar/@23.7380412,90.4140123,17z/data=x"), (23.7380412, 90.4140123))
        self.assertEqual(collect.parse_coords("https://maps.google.com/?q=23.71,90.39"), (23.71, 90.39))
        self.assertEqual(collect.parse_coords(
            "https://www.google.com/maps/place/X/data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d23.7189!4d90.3881"),
            (23.7189, 90.3881))

    def test_rejects_nonsense(self):
        self.assertIsNone(collect.parse_coords("Shantinagar"))
        self.assertIsNone(collect.parse_coords("123.4, 90.4"))

    def test_lat_lon_in_request_needs_no_network(self):
        a = collect.resolve_area(None, {"name": "Here", "coords": "23.7, 90.4"})
        self.assertEqual((a["lat"], a["lon"], a["radius_km"], a["found_by"]), (23.7, 90.4, 5.0, "coordinates"))


class JobsTest(unittest.TestCase):
    def test_names_stay_inside_the_output_folder(self):
        self.assertTrue(gaps_jobs.stem_ok("mitford"))
        self.assertTrue(gaps_jobs.stem_ok("শান্তিনগর"))  # Bangla names, vowel signs included
        for bad in ("", "..", "../config", "a/b", "a\\b", "c:x"):
            self.assertFalse(gaps_jobs.stem_ok(bad), bad)

    def test_safe_name_keeps_bangla(self):
        self.assertEqual(gaps_jobs.safe_name("Volunteer in Shantinagar (Dhaka)"), "Volunteer_in_Shantinagar_Dhaka")
        self.assertEqual(gaps_jobs.safe_name("শান্তিনগর"), "শান্তিনগর")

    def test_a_request_needs_an_area(self):
        self.assertEqual(gaps_jobs.start({"name": "x", "areas": []}), (None, "Add at least one area."))


if __name__ == "__main__":
    unittest.main()
