from .planning import fill_events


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
        fill_events(conn, owner, zone, self.clock(), self.records, self.queue, series)

    def save_entry(
        self,
        owner,
        kind,
        title,
        day,
        start,
        period="once",
        until=None,
        end=None,
        room=None,
        teacher=None,
        lesson_type=None,
        place=None,
        note=None,
    ):
        with self.db.transaction(write=True) as conn:
            key = self.records.save_entry(
                conn,
                owner,
                kind,
                title,
                day,
                start,
                period,
                until,
                end,
                room,
                teacher,
                lesson_type,
                place,
                note,
            )
            if kind == "event":
                self._fill(conn, owner, {key})
            return key

    def entries(self, owner, day):
        with self.db.transaction() as conn:
            return self.records.entries(conn, owner, day)

    def move(self, owner, entry_id, original_day, new_day, new_start, scope):
        with self.db.transaction(write=True) as conn:
            retired = self.records.move(
                conn, owner, entry_id, original_day, new_day, new_start, scope
            )
            self._clear(conn, owner, entry_id, original_day, scope, retired)
            self._fill(conn, owner)

    def cancel(self, owner, entry_id, original_day, scope):
        with self.db.transaction(write=True) as conn:
            retired = self.records.cancel(conn, owner, entry_id, original_day, scope)
            self._clear(conn, owner, entry_id, original_day, scope, retired)

    def _clear(self, conn, owner, entry_id, day, scope, retired):
        if scope == "one":
            self.queue.replace(conn, owner, "event", f"{entry_id}:{day}", [])
        else:
            self.queue.clear_series(conn, owner, entry_id, day)
            for segment in retired or ():
                self.queue.clear_series(conn, owner, segment, "0001-01-01")

    def edit_entry(self, owner, entry_id, fields, *, original_day=None):
        with self.db.transaction(write=True) as conn:
            self.records.edit_entry(
                conn, owner, entry_id, fields, original_day=original_day
            )
            self.queue.clear_series(conn, owner, entry_id, "0001-01-01")
            self._fill(conn, owner, {entry_id})

    def refill(self):
        with self.db.transaction() as conn:
            owners = self.profiles.owners(conn)
        for owner in owners:
            with self.db.transaction(write=True) as conn:
                self._fill(conn, owner)
