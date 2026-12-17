from __future__ import annotations

from .planning import event_text, fill_events


class ScheduleCommands:
    def __init__(self, database, records, queue, profiles, clock):
        self.db = database
        self.records = records
        self.queue = queue
        self.profiles = profiles
        self.clock = clock

    def _fill(self, conn, owner, series=None):
        zone = self.profiles.zone(conn, owner)
        if zone is None:
            raise ValueError("Сначала выберите часовой пояс.")
        fill_events(
            conn, owner, zone, self.clock(), self.records, self.queue, series
        )

    def save_entry(
        self, owner: int, *, kind: str, **fields: str | None
    ) -> int:
        with self.db.transaction(write=True) as conn:
            tz = self.profiles.zone(conn, owner)
            key = self.records.save_entry(
                conn, owner, kind=kind, tz=tz, **fields
            )
            if kind == "event":
                self._fill(conn, owner, {key})
            return key

    def entries(self, owner: int, day: str) -> list[dict]:
        with self.db.transaction() as conn:
            return self.records.entries(
                conn, owner, day, self.profiles.zone(conn, owner)
            )

    def move(
        self,
        owner: int,
        entry_id: int,
        original_day: str,
        new_day: str,
        new_start: str,
        scope: str,
    ) -> None:
        with self.db.transaction(write=True) as conn:
            retired = self.records.move(
                conn,
                owner,
                entry_id,
                original_day,
                new_day,
                new_start,
                scope,
                tz=self.profiles.zone(conn, owner),
            )
            self._clear(conn, owner, entry_id, original_day, scope, retired)
            self._fill(conn, owner)

    def cancel(
        self, owner: int, entry_id: int, original_day: str, scope: str
    ) -> None:
        with self.db.transaction(write=True) as conn:
            retired = self.records.cancel(
                conn, owner, entry_id, original_day, scope
            )
            self._clear(conn, owner, entry_id, original_day, scope, retired)

    def _clear(self, conn, owner, entry_id, day, scope, retired):
        if scope == "one":
            self.queue.replace(conn, owner, "event", f"{entry_id}:{day}", [])
        else:
            for segment in (entry_id, *retired):
                first = day if segment == entry_id else "0001-01-01"
                kept = self.records.moved_slots(conn, segment)
                if segment == entry_id:
                    kept.pop(day, None)
                self.queue.clear_series(conn, owner, segment, first, keep=kept)

    def edit_entry(
        self,
        owner: int,
        entry_id: int,
        fields: dict,
        *,
        original_day: str | None = None,
    ) -> None:
        with self.db.transaction(write=True) as conn:
            item = self.records.edit_entry(
                conn,
                owner,
                entry_id,
                fields,
                original_day=original_day,
                tz=self.profiles.zone(conn, owner),
            )
            if item["kind"] == "event":
                tz = self.profiles.zone(conn, owner)
                for day in self.queue.active_days(conn, owner, entry_id):
                    slot = self.records.occurrence(
                        conn, owner, entry_id, day, tz
                    )
                    self.queue.update_text(
                        conn,
                        owner,
                        "event",
                        f"{entry_id}:{day}",
                        event_text(item, slot["day"], slot["start"]),
                    )
                # Insert newly eligible times without replacing retries.
                self._fill(conn, owner, {entry_id})

    def refill(self) -> None:
        with self.db.transaction() as conn:
            owners = self.profiles.owners(conn)
        for owner in owners:
            with self.db.transaction(write=True) as conn:
                self._fill(conn, owner)
