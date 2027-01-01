from discord_http import Client, tasks

@tasks.loop(seconds=5)
async def test_loop():
    print("Hi there, I will run every 5 seconds!")


class CustomClient(Client):
    async def setup_hook(self):
        # A loop does nothing until you start it, and it can only start once the bot is booting
        test_loop.start()


client = CustomClient(
    token="BOT_TOKEN"
)


client.start(host="127.0.0.1", port=8080)
