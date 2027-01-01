"""What travels through Kafka: one table with the whole city, and a few notes such as the time.

One message is one moment, so nobody ever sees half a city. Arrow keeps the column types.
"""

from datetime import datetime

import pyarrow as pa


def pack(table: pa.Table, time: datetime, **notes: str) -> bytes:
    notes = {"time": time.isoformat(), **notes}
    buffer = pa.BufferOutputStream()
    options = pa.ipc.IpcWriteOptions(compression="zstd")
    table = table.replace_schema_metadata(notes)
    with pa.ipc.new_stream(buffer, table.schema, options=options) as writer:
        writer.write_table(table)
    return buffer.getvalue().to_pybytes()


def unpack(message: bytes) -> tuple[pa.Table, datetime, dict[str, str]]:
    table = pa.ipc.open_stream(message).read_all()
    notes = {key.decode(): value.decode() for key, value in (table.schema.metadata or {}).items()}
    return table, datetime.fromisoformat(notes.pop("time")), notes
