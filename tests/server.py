from tests.fakes import ADMIN_KEY, SENSOR_KEY

ADMIN = {"X-API-Key": ADMIN_KEY}
SENSOR = {"X-API-Key": SENSOR_KEY}


class Server:
    """A running app whose time is moved by the test."""

    def __init__(self, client, clock):
        self.client = client
        self.clock = clock
        self.container = client.app.state.container

    def on_loop(self, function, *args):
        """Run on the server's event loop, where live state may be touched."""

        async def call():
            return function(*args)

        return self.client.portal.call(call)

    def run(self, seconds, *sensor_ids):
        def second():
            for sensor_id in sensor_ids:
                self.container.telemetry.ingest(sensor_id, "OK")
            self.clock.advance(1)
            self.container.watchdog.tick()

        for _ in range(seconds):
            self.on_loop(second)

    def decision(self):
        return self.client.get("/api/v1/junction/decision", headers=SENSOR).json()

    def rows(self, sql):
        self.client.portal.call(self.container.writer.flush)
        return [tuple(row) for row in self.container.database.query(sql)]
