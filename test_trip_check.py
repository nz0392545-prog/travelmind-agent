import unittest
from datetime import date

from trip_check import parse_final, trip_days, verify


class TripTests(unittest.TestCase):
    def setUp(self):
        self.start = date(2027, 1, 1)
        self.end = date(2027, 1, 2)
        self.plan = {
            "start_date": "2027-01-01",
            "end_date": "2027-01-02",
            "days": [{"date": "2027-01-01"}, {"date": "2027-01-02"}],
            "budget": {
                "total_attractions": 100,
                "total_hotels": 300,
                "total_meals": 150,
                "total_transportation": 50,
                "total": 600,
            },
        }

    def test_same_day(self):
        self.assertEqual(trip_days(self.start, self.start), 1)

    def test_valid(self):
        verify(self.plan, self.start, self.end)

    def test_reverse(self):
        with self.assertRaises(ValueError):
            trip_days(self.end, self.start)

    def test_missing_day(self):
        self.plan["days"].pop()
        with self.assertRaisesRegex(ValueError, "漏天"):
            verify(self.plan, self.start, self.end)

    def test_duplicate(self):
        self.plan["days"][1]["date"] = "2027-01-01"
        with self.assertRaisesRegex(ValueError, "重复"):
            verify(self.plan, self.start, self.end)

    def test_wrong_total(self):
        self.plan["budget"]["total"] = 500
        with self.assertRaisesRegex(ValueError, "600"):
            verify(self.plan, self.start, self.end)

    def test_bad_amount(self):
        self.plan["budget"]["total"] = "600元"
        with self.assertRaisesRegex(ValueError, "非负数"):
            verify(self.plan, self.start, self.end)

    def test_mixed_json(self):
        with self.assertRaises(ValueError):
            parse_final("{} {}")

    def test_fence(self):
        self.assertEqual(parse_final('```json\n{"days": []}\n```'), {"days": []})


if __name__ == "__main__":
    unittest.main()
