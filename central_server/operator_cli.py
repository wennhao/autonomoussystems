import asyncio

HELP = """commands:
  line [spacing]        switch to line pattern (optional new spacing, m)
  circle [radius]       switch to circle pattern (optional new radius, m)
  triangle [side]       switch to triangle pattern (optional new side, m)
  center <x> <y>        set the pattern centre (m)
  status                print pattern, publish state, assignment table, robots
  halt                  broadcast a halt to every active robot
  stop                  pause publishing (planning continues, no commands sent)
  start                 resume publishing
  help                  show this help
  quit                  stop the server and exit
"""


class OperatorCli:
    """Minimal interactive operator console for the mondelinge toets.

    Runs as a coroutine on the server's event loop; blocking stdin reads are
    pushed to the default executor so they never stall the MQTT/trigger tasks.
    """

    def __init__(self, server):
        self.server = server

    async def run(self):
        loop = asyncio.get_running_loop()
        print(HELP, end="")
        while not self.server.stopping:
            try:
                line = await loop.run_in_executor(None, input, "swarm> ")
            except (EOFError, KeyboardInterrupt):
                self.server.request_shutdown()
                return
            self._handle(line.strip())

    def _handle(self, line):
        if not line:
            return
        parts = line.split()
        command, args = parts[0].lower(), parts[1:]
        try:
            self._dispatch(command, args)
        except (ValueError, IndexError) as error:
            print(f"error: {error}")

    def _dispatch(self, command, args):
        server = self.server
        if command in ("line", "circle", "triangle"):
            param = float(args[0]) if args else None
            server.patterns.set(kind=command, param=param)
            print(f"pattern -> {server.patterns.kind} "
                  f"(param={server.patterns.param}, centre={server.patterns.center})")
        elif command == "center":
            server.patterns.set(center=(float(args[0]), float(args[1])))
            print(f"centre -> {server.patterns.center}")
        elif command == "status":
            server.print_status()
        elif command == "halt":
            count = server.halt_all()
            print(f"halt broadcast to {count} active robot(s)")
        elif command == "stop":
            server.publishing = False
            print("publishing paused")
        elif command == "start":
            server.publishing = True
            print("publishing resumed")
        elif command == "help":
            print(HELP, end="")
        elif command in ("quit", "exit"):
            server.request_shutdown()
        else:
            print(f"unknown command {command!r}; type 'help'")
