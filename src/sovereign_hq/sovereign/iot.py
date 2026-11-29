"""The agentic nervous system over MQTT: the truck publishes telemetry, the agent sends commands.

Topics (one set per reefer unit):
  caravan/reefer/<unit>/telemetry   raw sensor values, from the truck, every simulated minute
  caravan/reefer/<unit>/command     compressor commands, from the agent
  caravan/reefer/<unit>/status      what the edge controller did, from the truck
"""

import json
import queue
import time
from collections.abc import Callable

import paho.mqtt.client as mqtt
from pydantic import ValidationError

from sovereign_hq.sovereign.physical import (
    Command,
    EdgeController,
    Limits,
    Mode,
    PhysicalState,
    ReeferSim,
    decide,
    from_raw,
    topic,
)

Say = Callable[[str], None]


def connect(client_id: str, host: str, port: int) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.connect(host, port)
    return client


def run_truck(
    unit: str, host: str, port: int, minutes: int, tick: float, fault_at: int | None, say: Say
) -> None:
    """The reefer and its edge controller: sense, protect, obey (if safe), report."""
    commands: queue.Queue[dict] = queue.Queue()
    client = connect(f"truck-{unit}", host, port)
    client.on_message = lambda _client, _userdata, message: commands.put(
        json.loads(message.payload)
    )
    client.subscribe(topic(unit, "command"), qos=1)
    client.loop_start()
    sim, edge = ReeferSim(unit), EdgeController(Limits())

    def report(minute: int, event: str) -> None:
        status = {"unit": unit, "minute": minute, "mode": edge.mode, "tripped": edge.tripped}
        client.publish(topic(unit, "status"), json.dumps({**status, "event": event}), qos=1)
        say(f"minute {minute:3d} | {event} (mode {edge.mode})")

    try:
        for _ in range(minutes):
            faulty = fault_at is not None and sim.minute + 1 >= fault_at
            raw = sim.step(edge.mode, overcurrent=faulty)
            try:
                state = from_raw(raw)
            except ValidationError:
                report(raw["minute"], "sensor fault: reading ignored")
                continue
            if reason := edge.interlock(state):
                report(state.minute, f"INTERLOCK {reason}")
            while not commands.empty():
                command = Command.model_validate(commands.get())
                decision = edge.apply(command, state.minute)
                verdict = "accepted" if decision.accepted else "REFUSED"
                report(state.minute, f"{command.compressor} {verdict}: {decision.reason}")
            client.publish(topic(unit, "telemetry"), json.dumps(raw))
            time.sleep(tick)
    finally:
        client.loop_stop()
        client.disconnect()


def run_agent(
    unit: str,
    host: str,
    port: int,
    say: Say,
    policy: Callable[[PhysicalState], Mode] = decide,
    idle_seconds: float = 30.0,
) -> None:
    """Read telemetry, decide, send a command when the compressor should change."""
    inbox: queue.Queue[tuple[str, dict]] = queue.Queue()
    client = connect(f"agent-{unit}", host, port)
    client.on_message = lambda _client, _userdata, message: inbox.put(
        (message.topic, json.loads(message.payload))
    )
    client.subscribe([(topic(unit, "telemetry"), 0), (topic(unit, "status"), 1)])
    client.loop_start()
    last_sent = -10**6
    try:
        while True:
            try:
                where, data = inbox.get(timeout=idle_seconds)
            except queue.Empty:
                say("No telemetry for a while: the truck has stopped.")
                return
            if where.endswith("/status"):
                say(f"  truck says: {data['event']}")
                continue
            try:
                state = from_raw(data)
            except ValidationError:
                continue
            wanted = policy(state)
            if wanted != state.compressor_mode and state.minute - last_sent >= 3:
                reason = f"{state.temperature_c:.1f} °C, want {wanted}"
                command = Command(
                    unit=unit, compressor=wanted, issued_by="reefer-agent", reason=reason
                )
                client.publish(topic(unit, "command"), command.model_dump_json(), qos=1)
                say(f"minute {state.minute:3d} | {reason}: sent {wanted}")
                last_sent = state.minute
    finally:
        client.loop_stop()
        client.disconnect()
