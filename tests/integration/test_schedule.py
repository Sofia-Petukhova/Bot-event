import sqlite3
import unittest

from bot.db import schedule


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        schedule.init(self.conn)
        self.owner = 12345678901

    def event(self, **fields):
        defaults = {
            "kind": "event",
            "title": "Встреча",
            "day": "2026-01-03",
            "start": "10:00",
        }
        return schedule.save_entry(
            self.conn, self.owner, **{**defaults, **fields}
        )

    def on(self, day):
        return schedule.entries(self.conn, self.owner, day)

    def test_day_returns_complete_cards_in_time_order_and_isolates_owner(self):
        event = self.event(place="Зал", note="Пропуск")
        lesson = self.event(
            kind="class",
            title="Математика",
            start="09:00",
            end="10:00",
            room="401",
            lesson_type="Консультация",
        )
        self.assertEqual(
            self.on("2026-01-03"),
            [
                {
                    "id": lesson,
                    "kind": "class",
                    "period": "once",
                    "until": None,
                    "title": "Математика",
                    "day": "2026-01-03",
                    "original_day": "2026-01-03",
                    "start": "09:00",
                    "end": "10:00",
                    "room": "401",
                    "teacher": None,
                    "lesson_type": "Консультация",
                    "place": None,
                    "note": None,
                },
                {
                    "id": event,
                    "kind": "event",
                    "period": "once",
                    "until": None,
                    "title": "Встреча",
                    "day": "2026-01-03",
                    "original_day": "2026-01-03",
                    "start": "10:00",
                    "end": None,
                    "room": None,
                    "teacher": None,
                    "lesson_type": None,
                    "place": "Зал",
                    "note": "Пропуск",
                },
            ],
        )
        self.assertEqual(schedule.entries(self.conn, 42, "2026-01-03"), [])
        for operation, args in [
            (schedule.cancel, ("2026-01-03", "one")),
            (schedule.move, ("2026-01-03", "2026-01-04", "11:00", "one")),
            (schedule.edit_entry, ({"title": "Чужая правка"},)),
        ]:
            with (
                self.subTest(operation=operation.__name__),
                self.assertRaises(LookupError),
            ):
                operation(self.conn, 42, event, *args)

    def test_move_one_and_cancel_next_biweekly_lesson(self):
        lesson = self.event(
            kind="class", end="11:30", period="biweekly", until="2026-02-14"
        )
        schedule.move(
            self.conn,
            self.owner,
            lesson,
            "2026-01-17",
            "2026-02-01",
            "12:00",
            "one",
        )
        schedule.cancel(self.conn, self.owner, lesson, "2026-01-31", "one")
        self.assertEqual(self.on("2026-01-17"), [])
        self.assertEqual(self.on("2026-01-31"), [])
        self.assertEqual(self.on("2026-01-03")[0]["start"], "10:00")
        self.assertEqual(self.on("2026-02-14")[0]["start"], "10:00")
        self.assertEqual(self.on("2026-02-28"), [])
        [moved] = self.on("2026-02-01")
        self.assertEqual(moved["id"], lesson)
        self.assertEqual(moved["original_day"], "2026-01-17")
        self.assertEqual(moved["start"], "12:00")
        self.assertEqual(moved["end"], "13:30")
        schedule.cancel(
            self.conn, self.owner, lesson, moved["original_day"], "one"
        )
        self.assertEqual(self.on("2026-02-01"), [])

    def test_move_following_keeps_history_and_transfers_exceptions(self):
        event = self.event(
            period="weekly", until="2026-02-15", place="Аудитория"
        )
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-03",
            "2026-02-03",
            "18:00",
            "one",
        )
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-10",
            "2026-01-11",
            "20:00",
            "one",
        )
        schedule.cancel(self.conn, self.owner, event, "2026-01-17", "one")
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-24",
            "2026-02-10",
            "17:00",
            "one",
        )
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-10",
            "2026-01-12",
            "14:00",
            "following",
        )

        [history] = self.on("2026-02-03")
        self.assertEqual(history["id"], event)
        self.assertEqual(history["until"], "2026-01-09")
        for absent in (
            "2026-01-10",
            "2026-01-11",
            "2026-01-19",
            "2026-01-26",
            "2026-02-16",
        ):
            self.assertEqual(self.on(absent), [], absent)
        [first] = self.on("2026-01-12")
        self.assertNotEqual(first["id"], event)
        self.assertEqual(first["original_day"], "2026-01-12")
        self.assertEqual(first["start"], "14:00")
        self.assertEqual(first["place"], "Аудитория")
        self.assertEqual(first["period"], "weekly")
        self.assertEqual(first["until"], "2026-02-15")
        [exception] = self.on("2026-02-10")
        self.assertEqual(exception["id"], first["id"])
        self.assertEqual(exception["original_day"], "2026-01-26")
        self.assertEqual(exception["start"], "17:00")
        self.assertEqual(self.on("2026-02-09")[0]["start"], "14:00")

    def test_move_following_preserves_class_duration_across_midnight(self):
        lesson = self.event(kind="class", end="11:30", period="weekly")
        schedule.move(
            self.conn,
            self.owner,
            lesson,
            "2026-01-10",
            "2026-01-10",
            "23:00",
            "following",
        )
        self.assertEqual(self.on("2026-01-03")[0]["end"], "11:30")
        [first] = self.on("2026-01-10")
        [second] = self.on("2026-01-17")
        self.assertEqual((first["start"], first["end"]), ("23:00", "00:30"))
        self.assertEqual((second["start"], second["end"]), ("23:00", "00:30"))

    def test_cancel_following_keeps_earlier_moves_and_removes_later_moves(
        self,
    ):
        event = self.event(period="daily")
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-04",
            "2026-02-01",
            "11:00",
            "one",
        )
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-06",
            "2026-02-02",
            "12:00",
            "one",
        )
        schedule.cancel(
            self.conn, self.owner, event, "2026-01-05", "following"
        )
        self.assertTrue(self.on("2026-01-03"))
        self.assertEqual(self.on("2026-01-04"), [])
        self.assertEqual(self.on("2026-01-05"), [])
        self.assertEqual(self.on("2026-01-25"), [])
        self.assertEqual(
            self.on("2026-02-01")[0]["original_day"], "2026-01-04"
        )
        self.assertEqual(self.on("2026-02-02"), [])

    def test_following_on_once_preserves_identity_when_moved_then_cancels(
        self,
    ):
        event = self.event()
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-03",
            "2026-01-02",
            "09:00",
            "following",
        )
        self.assertEqual(self.on("2026-01-03"), [])
        self.assertEqual(self.on("2026-01-02")[0]["id"], event)
        schedule.cancel(
            self.conn, self.owner, event, "2026-01-03", "following"
        )
        self.assertEqual(self.on("2026-01-02"), [])

    def test_only_scheduled_original_dates_can_be_changed(self):
        event = self.event(period="weekly")
        with self.assertRaises(LookupError):
            schedule.cancel(self.conn, self.owner, event, "2026-01-04", "one")
        schedule.cancel(self.conn, self.owner, event, "2026-01-10", "one")
        with self.assertRaises(LookupError):
            schedule.move(
                self.conn,
                self.owner,
                event,
                "2026-01-10",
                "2026-01-11",
                "10:00",
                "one",
            )
        self.assertEqual(self.on("2026-01-11"), [])

    def test_edit_descriptive_fields_applies_to_moved_occurrence(self):
        event = self.event(note="Старая заметка")
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-03",
            "2026-01-04",
            "14:00",
            "one",
        )
        schedule.edit_entry(
            self.conn, self.owner, event, {"title": "Семинар", "note": None}
        )
        [card] = self.on("2026-01-04")
        self.assertEqual(card["title"], "Семинар")
        self.assertIsNone(card["note"])
        self.assertEqual(card["start"], "14:00")
        with self.assertRaises(ValueError):
            schedule.edit_entry(
                self.conn, self.owner, event, {"start": "19:00"}
            )

    def test_edit_class_end_updates_the_duration_used_by_moved_occurrences(
        self,
    ):
        lesson = self.event(kind="class", end="11:00", period="weekly")
        schedule.move(
            self.conn,
            self.owner,
            lesson,
            "2026-01-10",
            "2026-01-11",
            "14:00",
            "one",
        )
        schedule.edit_entry(self.conn, self.owner, lesson, {"end": "11:45"})
        self.assertEqual(self.on("2026-01-03")[0]["end"], "11:45")
        self.assertEqual(self.on("2026-01-11")[0]["end"], "15:45")

    def test_edit_end_rejects_invalid_times_and_events(self):
        lesson = self.event(kind="class", end="11:00")
        for end in ("27:00", "11:30+03:00", "10:00"):
            with self.subTest(end=end), self.assertRaises(ValueError):
                schedule.edit_entry(
                    self.conn, self.owner, lesson, {"end": end}
                )
        for end in (None, 11):
            with self.subTest(end=end), self.assertRaises(TypeError):
                schedule.edit_entry(
                    self.conn, self.owner, lesson, {"end": end}
                )
        self.assertEqual(self.on("2026-01-03")[0]["end"], "11:00")
        event = self.event()
        with self.assertRaises(ValueError):
            schedule.edit_entry(self.conn, self.owner, event, {"end": "11:30"})

    def test_edit_end_from_moved_class_uses_its_displayed_start(self):
        lesson = self.event(kind="class", end="11:00", period="weekly")
        schedule.move(
            self.conn,
            self.owner,
            lesson,
            "2026-01-10",
            "2026-01-11",
            "14:00",
            "one",
        )
        schedule.edit_entry(
            self.conn,
            self.owner,
            lesson,
            {"end": "15:30"},
            original_day="2026-01-10",
        )
        [moved] = self.on("2026-01-11")
        self.assertEqual((moved["start"], moved["end"]), ("14:00", "15:30"))
        [regular] = self.on("2026-01-17")
        self.assertEqual(
            (regular["start"], regular["end"]), ("10:00", "11:30")
        )

    def test_caller_can_roll_back_series_split(self):
        event = self.event(period="weekly")
        self.conn.commit()
        self.conn.execute("BEGIN")
        schedule.init(self.conn)
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-10",
            "2026-01-11",
            "11:00",
            "following",
        )
        self.assertTrue(self.on("2026-01-11"))
        self.conn.rollback()
        self.assertEqual(self.on("2026-01-11"), [])
        self.assertEqual(self.on("2026-01-10")[0]["id"], event)

    def test_range_includes_relocated_occurrences_from_outside_window(self):
        event = self.event()
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-01-03",
            "2026-02-02",
            "11:00",
            "one",
        )
        self.event(day="2026-02-01", period="daily", until="2026-02-02")
        rows = schedule.entries_between(
            self.conn, self.owner, "2026-02-01", "2026-02-03"
        )
        self.assertEqual(
            [(row["day"], row["start"]) for row in rows],
            [
                ("2026-02-01", "10:00"),
                ("2026-02-02", "10:00"),
                ("2026-02-02", "11:00"),
            ],
        )
        self.assertEqual(rows[-1]["original_day"], "2026-01-03")

    def test_move_following_beyond_last_day_rejects_before_writing(self):
        event = self.event(period="weekly", until="2026-01-17")
        with self.assertRaises(ValueError):
            schedule.move(
                self.conn,
                self.owner,
                event,
                "2026-01-10",
                "2026-01-18",
                "10:00",
                "following",
            )
        self.assertEqual(self.on("2026-01-10")[0]["id"], event)
        self.assertEqual(self.on("2026-01-18"), [])

    def test_following_keeps_later_slot_moved_into_history(
        self,
    ):
        event = self.event(
            day="2026-11-19", period="weekly", until="2026-12-03"
        )
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-12-03",
            "2026-11-20",
            "14:00",
            "one",
        )
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-11-26",
            "2026-11-27",
            "12:00",
            "following",
        )
        [history] = self.on("2026-11-20")
        self.assertEqual(
            (history["id"], history["original_day"], history["start"]),
            (event, "2026-12-03", "14:00"),
        )
        self.assertEqual(self.on("2026-11-27")[0]["start"], "12:00")
        self.assertEqual(self.on("2026-12-03"), [])

    def test_cancel_following_traverses_multiple_continuations(self):
        event = self.event(day="2026-11-23", period="weekly")
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-12-07",
            "2026-12-08",
            "12:00",
            "following",
        )
        first = self.on("2026-12-08")[0]["id"]
        schedule.move(
            self.conn,
            self.owner,
            first,
            "2026-12-15",
            "2026-12-16",
            "14:00",
            "following",
        )
        second = self.on("2026-12-16")[0]["id"]
        affected = schedule.cancel(
            self.conn, self.owner, event, "2026-11-30", "following"
        )
        self.assertEqual(set(affected), {first, second})
        self.assertEqual(self.on("2026-11-23")[0]["id"], event)
        for absent in (
            "2026-11-30",
            "2026-12-08",
            "2026-12-15",
            "2026-12-16",
            "2026-12-23",
        ):
            self.assertEqual(self.on(absent), [], absent)

    def test_move_following_rebuilds_continuations_on_new_cadence(self):
        event = self.event(day="2026-11-23", period="weekly")
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-12-07",
            "2026-12-08",
            "12:00",
            "following",
        )
        old_continuation = self.on("2026-12-08")[0]["id"]
        schedule.cancel(
            self.conn, self.owner, old_continuation, "2026-12-15", "one"
        )
        affected = schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-11-30",
            "2026-12-02",
            "13:00",
            "following",
        )
        self.assertEqual(set(affected), {old_continuation})
        self.assertEqual(self.on("2026-11-23")[0]["id"], event)
        for absent in ("2026-11-30", "2026-12-08", "2026-12-15", "2026-12-16"):
            self.assertEqual(self.on(absent), [], absent)
        for shifted in ("2026-12-02", "2026-12-09", "2026-12-23"):
            self.assertEqual(self.on(shifted)[0]["start"], "13:00")

    def test_move_following_does_not_revive_a_previously_cancelled_tail(self):
        event = self.event(day="2026-11-23", period="weekly")
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-12-07",
            "2026-12-08",
            "12:00",
            "following",
        )
        continuation = self.on("2026-12-08")[0]["id"]
        schedule.cancel(
            self.conn, self.owner, continuation, "2026-12-15", "following"
        )
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-11-30",
            "2026-12-02",
            "13:00",
            "following",
        )
        self.assertEqual(self.on("2026-12-09")[0]["start"], "13:00")
        self.assertEqual(self.on("2026-12-16"), [])

    def test_past_override_suppresses_replacement_in_new_cadence(
        self,
    ):
        event = self.event(day="2026-11-19", period="weekly")
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-12-03",
            "2026-11-20",
            "14:00",
            "one",
        )
        schedule.move(
            self.conn,
            self.owner,
            event,
            "2026-11-26",
            "2026-11-27",
            "12:00",
            "following",
        )
        self.assertEqual(self.on("2026-11-20")[0]["id"], event)
        self.assertEqual(self.on("2026-12-04"), [])
        self.assertEqual(self.on("2026-12-11")[0]["start"], "12:00")
