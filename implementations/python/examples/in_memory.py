"""Run from the repository root with PYTHONPATH=implementations/python."""

from tacr import BytesSource, Engine

source = b"TACR transfers immutable bytes."
context = "local-demo"
sender = Engine()
receiver = Engine()
transfer_id = sender.create_send(context, BytesSource(source), 5, 320)

while sender.step() is not None:
    pass
offer = receiver.receive(*sender.pull()).offer
receiver.accept(offer)
receiver.retry(context, transfer_id)

sender.receive(*receiver.pull())
while (outgoing := sender.pull()) is not None:
    receiver.receive(*outgoing)

while receiver.step() is not None:
    pass
sender.receive(*receiver.pull())
receiver.receive(*sender.pull())

output = receiver.verified_output(context, transfer_id)
assert receiver.status(context, transfer_id).confirmed
assert output.read(0, output.length) == source
print(output.read(0, output.length).decode())
