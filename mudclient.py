#!/usr/bin/env python3
"""Simple terminal MUD client for testing the proxy."""
import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))


async def mud_client(host='127.0.0.1', port=1234):
    reader, writer = await asyncio.open_connection(host, port)
    print(f'Connected to {host}:{port}\n')

    async def receive():
        while True:
            data = await reader.read(4096)
            if not data:
                print('\n[Connection closed]')
                break
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()

    async def send():
        loop = asyncio.get_event_loop()
        while True:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:
                break
            writer.write(line.encode('utf-8', errors='replace'))
            await writer.drain()

    await asyncio.gather(receive(), send())


if __name__ == '__main__':
    host = sys.argv[1] if len(sys.argv) > 1 else '127.0.0.1'
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 1234
    try:
        asyncio.run(mud_client(host, port))
    except KeyboardInterrupt:
        pass
    except ConnectionRefusedError:
        print(f'Connection refused to {host}:{port}')
