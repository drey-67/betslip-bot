import os
import logging
import httpx
import base64
from telegram import Update, constants
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
GROQ_API_KEY = os.environ["GROQ_API_KEY"]
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


async def download_telegram_image(file_id: str, bot) -> bytes | None:
    try:
        file = await bot.get_file(file_id)
        file_bytes = await file.download_as_bytearray()
        logger.info(f"Downloaded image: {len(file_bytes)} bytes")
        return bytes(file_bytes)
    except Exception as e:
        logger.error(f"Image download error: {e}")
        return None


async def analyze_betslip_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> str:
    image_b64 = base64.b64encode(image_bytes).decode("utf-8")
    logger.info(f"Sending image to Groq: {len(image_bytes)} bytes")

    prompt = """You are an expert sports betting analyst. The user sent a screenshot of their betslip.

Extract all selections visible:
- Teams / participants
- Market type (1X2, Over/Under, BTTS, Handicap, etc.)
- Their pick and odds

For EACH selection:
1. Risk level: 🔴 HIGH RISK / 🟡 MEDIUM RISK / 🟢 LOW RISK
2. Reason (1-2 sentences)
3. Suggestion if risky

At the end:
- 🎯 *Overall Slip Score:* X/10
- ⚠️ *Riskiest Pick:* [name it]
- 💡 *Top Tip:* one way to improve the slip

Use Telegram markdown (*bold*). Be direct and practical."""

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": "meta-llama/llama-4-scout-17b-16e-instruct",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{mime_type};base64,{image_b64}"
                        }
                    },
                    {
                        "type": "text",
                        "text": prompt
                    }
                ]
            }
        ],
        "max_tokens": 1800,
        "temperature": 0.7
    }

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(GROQ_URL, headers=headers, json=payload)
            logger.info(f"Groq status: {resp.status_code}")

            if resp.status_code != 200:
                error_body = resp.text
                logger.error(f"Groq error: {error_body}")
                return f"❌ *Analysis failed.*\n\nError: `{error_body[:300]}`"

            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()

    except httpx.TimeoutException:
        return "❌ Request timed out. Please try again."
    except Exception as e:
        logger.error(f"Groq exception: {e}", exc_info=True)
        return f"❌ Unexpected error: `{str(e)}`"


async def debug_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("🔧 Testing Groq API connection...")

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "meta-llama/llama-4-scout-17b-16e-instruct",
        "messages": [{"role": "user", "content": "Reply with exactly: API_OK"}],
        "max_tokens": 10
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(GROQ_URL, headers=headers, json=payload)
            if resp.status_code == 200:
                result = resp.json()["choices"][0]["message"]["content"]
                await update.message.reply_text(
                    f"✅ *Groq API is working!*\nResponse: `{result}`\n\nSend a betslip screenshot!",
                    parse_mode=constants.ParseMode.MARKDOWN,
                )
            else:
                await update.message.reply_text(
                    f"❌ *Groq API failed!*\n\nError: `{resp.text[:300]}`\n\n"
                    f"Check your GROQ\\_API\\_KEY at [console.groq.com](https://console.groq.com)",
                    parse_mode=constants.ParseMode.MARKDOWN,
                )
    except Exception as e:
        await update.message.reply_text(f"❌ Exception: `{str(e)}`", parse_mode=constants.ParseMode.MARKDOWN)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "👋 *Betslip Analyzer Bot*\n\n"
        "📸 Just *send me a screenshot* of your betslip and I'll instantly:\n\n"
        "• Read all your selections from the image\n"
        "• Rate each pick: 🔴 High / 🟡 Medium / 🟢 Low risk\n"
        "• Flag the most dangerous selection\n"
        "• Give you tips to improve the slip\n\n"
        "Works with *SportyBet, Bet9ja, 1xBet, Betway* and any bookie! 🎯",
        parse_mode=constants.ParseMode.MARKDOWN,
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "📖 *How to use:*\n\n"
        "1️⃣ Open your betting app\n"
        "2️⃣ Screenshot your betslip\n"
        "3️⃣ Send the screenshot here\n"
        "4️⃣ Get instant risk analysis ✅\n\n"
        "Use /debug to test your API connection.",
        parse_mode=constants.ParseMode.MARKDOWN,
    )


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    thinking_msg = await update.message.reply_text("📸 Got your betslip! Analyzing... ~10 seconds ⏳")

    photo = update.message.photo[-1]
    image_bytes = await download_telegram_image(photo.file_id, context.bot)

    if not image_bytes:
        await thinking_msg.edit_text("❌ Could not download the image. Please try again.")
        return

    analysis = await analyze_betslip_image(image_bytes, "image/jpeg")
    header = "📊 *Betslip Analysis*\n──────────────────────\n\n"

    try:
        await thinking_msg.edit_text(header + analysis, parse_mode=constants.ParseMode.MARKDOWN)
    except Exception:
        await thinking_msg.edit_text(header + analysis)


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    doc = update.message.document
    if not doc.mime_type or not doc.mime_type.startswith("image/"):
        await update.message.reply_text("⚠️ Please send a screenshot image, not a file.")
        return

    thinking_msg = await update.message.reply_text("📸 Got your image! Analyzing... ⏳")
    image_bytes = await download_telegram_image(doc.file_id, context.bot)

    if not image_bytes:
        await thinking_msg.edit_text("❌ Could not read image. Try sending as a regular photo.")
        return

    analysis = await analyze_betslip_image(image_bytes, doc.mime_type)
    header = "📊 *Betslip Analysis*\n──────────────────────\n\n"

    try:
        await thinking_msg.edit_text(header + analysis, parse_mode=constants.ParseMode.MARKDOWN)
    except Exception:
        await thinking_msg.edit_text(header + analysis)


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "📸 Just *screenshot your betslip* and send the image here!\n"
        "No typing needed — I read it straight from the picture. 🎯\n\n"
        "Use /debug to test your API connection.",
        parse_mode=constants.ParseMode.MARKDOWN,
    )


def main() -> None:
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("debug", debug_command))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.Document.IMAGE, handle_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    logger.info("🤖 Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
