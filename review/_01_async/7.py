import asyncio
import time

async def step(name, sec):
    print(f"[{time.strftime('%X')}] {name} 开始")
    await asyncio.sleep(sec)
    print(f"[{time.strftime('%X')}] {name} 结束")
    return name

async def main():
    start = time.time()
    results = await asyncio.gather(
        step("A", 2),
        step("B", 1),
        step("C", 3),
    )
    print("结果:", results)
    print(f"总耗时: {time.time() - start:.1f}s")

asyncio.run(main())