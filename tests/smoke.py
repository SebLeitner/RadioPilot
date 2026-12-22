import asyncio
import aiohttp

async def smoke():
    async with aiohttp.ClientSession() as session:
        async with session.ws_connect("http://127.0.0.1:18766/ws",origin="http://127.0.0.1:18766") as ws:
            state = await ws.receive_json(timeout=4)
            assert state["demo"]
            await ws.send_json(dict(op="quick",value="122800",com=1))
            while True:
                state = await ws.receive_json(timeout=4)
                if state["radios"][0]["active"]==122800000:
                    assert state["radios"][0]["standby"]==121975000
                    return

if __name__=="__main__":
    asyncio.run(smoke())
