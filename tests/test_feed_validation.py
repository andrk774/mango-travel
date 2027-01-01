import unittest

from pydantic import ValidationError

from supply import Feed, Point


class FeedValidation(unittest.TestCase):
    def test_conflicting_dates_keep_original_keys_in_error(self):
        day = "2027-08-08"
        key = " " + day + " "
        rates = {
            day: {"price": 10900, "capacity": 3},
            key: {"price": 10, "capacity": 0},
        }
        for sample in (rates, dict(reversed(list(rates.items())))):
            with self.assertRaises(ValidationError) as caught:
                Feed(
                    generated_at=1780000000,
                    currency="RUB",
                    offers=[{"key": "sample", "rates": sample}],
                )
            message = caught.exception.errors()[0]["msg"]
            self.assertIn(repr(key), message)
            self.assertIn(repr(day), message)
            self.assertEqual(sample[day]["price"], 10900)

    def test_coordinates(self):
        self.assertEqual(Point(label="Город", lat=1, lon=0).lat, 1)
        for lat, lon in [(True, False), (True, 0), (1, False), (False, 1), (1, True)]:
            with self.assertRaises(ValidationError):
                Point(label="Город", lat=lat, lon=lon)

    def test_units_and_versioned_costs(self):
        import supply

        day = "2030-01-01"
        target = {"country": "Россия", "nights": 2}

        def offer(**options):
            return supply.Offer(
                key="example", rates={day: {"price": 200, "capacity": 4}}, **options
            )

        with self.assertRaises(ValidationError):
            offer(unit="night")
        with self.assertRaises(ValidationError):
            offer(package_version=3, mandatory={"version": 2, "amounts": {day: 50}})
        with self.assertRaises(ValueError):
            offer(country="Китай").for_tour(target)
        self.assertEqual(
            offer(unit="room", occupancy=2).for_tour(target).rates[day].price, 100
        )
        with self.assertRaises(ValidationError):
            offer(
                package_version=3,
                mandatory={"version": 3, "amounts": {day: 50, day + " ": 0}},
            )
        result = offer(
            unit="night",
            nights=2,
            package_version=3,
            mandatory={"version": 3, "amounts": {day: 50}},
        )
        self.assertEqual(result.for_tour(target).rates[day].price, 450)
