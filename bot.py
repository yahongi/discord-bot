import os
from flask import Flask
from threading import Thread

import discord
from discord.ext import commands, tasks
from discord import app_commands
from discord.ui import View, Button, Modal, TextInput
from datetime import datetime, date, timedelta, time
import pytz
from supabase import create_client
import random
import asyncio
import io
from PIL import Image, ImageDraw, ImageFont

def get_today():
    tz = pytz.timezone("Asia/Tokyo")
    return datetime.now(tz).date()

def get_slot_setting_date():
    tz = pytz.timezone("Asia/Tokyo")
    now = datetime.now(tz)

    # 毎朝9時に設定更新
    if now.hour < 9:
        return (now.date() - timedelta(days=1)).isoformat()

    return now.date().isoformat()

def generate_slot_settings(
    event_type: str = "normal",
    force: bool = False
):
    setting_date = get_slot_setting_date()

    if event_type not in SLOT_EVENT_DISTRIBUTIONS:
        event_type = "normal"

    if not force:
        exists = supabase.table(
            "slot_machine_settings"
        ).select(
            "machine_id"
        ).eq(
            "setting_date",
            setting_date
        ).limit(1).execute()

        if exists.data:
            return False

    # 再抽選時は本日の設定を削除
    if force:
        supabase.table(
            "slot_machine_settings"
        ).delete().eq(
            "setting_date",
            setting_date
        ).execute()

    distribution = SLOT_EVENT_DISTRIBUTIONS[event_type]

    settings = []

    for setting, count in distribution.items():
        settings.extend([setting] * count)

    random.shuffle(settings)

    now_text = datetime.now(
        pytz.timezone("Asia/Tokyo")
    ).isoformat()

    rows = []

    for machine_id, setting in enumerate(settings, start=1):
        rows.append({
            "machine_id": machine_id,
            "setting": setting,
            "setting_date": setting_date,
            "updated_at": now_text
        })

    # 100台の設定を保存
    supabase.table(
        "slot_machine_settings"
    ).insert(rows).execute()

    # 本日の営業タイプを保存
    supabase.table(
        "slot_event"
    ).upsert({
        "event_date": setting_date,
        "event_type": event_type,
        "updated_at": now_text
    }).execute()

    print(
        f"{SLOT_EVENT_NAMES[event_type]}で"
        f"本日の100台設定を生成しました",
        flush=True
    )

    return True
    
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
supabase_admin = create_client(
    os.environ["SUPABASE_URL"],
    os.environ["SUPABASE_ADMIN_KEY"]
)

TOKEN = os.environ["TOKEN"]
GUILD_ID = 1463536665632051213
LOG_CHANNEL_ID = 1513382077771546886

MALE_INTRO_CHANNEL_ID = 1463538621293396152
FEMALE_INTRO_CHANNEL_ID = 1463538649915330601
FLOWER_LOG_CHANNEL_ID = 1526955808317898762
TWO_MATCH_MULTIPLIERS = {
    1: 0.6,
    2: 0.7,
    3: 0.8,
    4: 0.9,
    5: 1.0,
    6: 1.1,
    7: 1.2,
    8: 1.3,
    9: 1.5
}

THREE_MATCH_MULTIPLIERS = {
    1: 2.0,
    2: 2.3,
    3: 2.7,
    4: 3.2,
    5: 3.8,
    6: 4.6,
    8: 6.5,
    9: 9.0
}

SLOT_INFO_PRICE = 1500

SLOT_INFO_NAMES = {
    0: "未購入",
    1: "簡易情報",
    2: "詳細情報",
    3: "設定確定情報"
}

SLOT_EVENT_DISTRIBUTIONS = {
    "normal": {
        1: 50,
        2: 25,
        3: 12,
        4: 8,
        5: 4,
        6: 1
    },
    "flower": {
        1: 40,
        2: 25,
        3: 15,
        4: 10,
        5: 7,
        6: 3
    },
    "hot": {
        1: 30,
        2: 25,
        3: 18,
        4: 15,
        5: 8,
        6: 4
    },
    "super_hot": {
        1: 20,
        2: 20,
        3: 20,
        4: 18,
        5: 14,
        6: 8
    }
}

SETTING_RATES = {
    1: {"two": 0.1500, "three": 0.0200},
    2: {"two": 0.1900, "three": 0.0300},
    3: {"two": 0.2400, "three": 0.0450},
    4: {"two": 0.2900, "three": 0.0650},
    5: {"two": 0.3400, "three": 0.0850},
    6: {"two": 0.4240, "three": 0.0900},
}

SYMBOL_WEIGHTS = {
    1: 20,
    2: 18,
    3: 16,
    4: 14,
    5: 11,
    6: 8,
    7: 6,
    8: 4,
    9: 3
}

THREE_MATCH_SYMBOLS = [
    1, 2, 3, 4, 5, 6, 8, 9
]


def choose_two_match_symbol():
    symbols = list(SYMBOL_WEIGHTS.keys())
    weights = list(SYMBOL_WEIGHTS.values())

    return random.choices(
        symbols,
        weights=weights,
        k=1
    )[0]


def choose_three_match_symbol():
    weights = [
        SYMBOL_WEIGHTS[symbol]
        for symbol in THREE_MATCH_SYMBOLS
    ]

    return random.choices(
        THREE_MATCH_SYMBOLS,
        weights=weights,
        k=1
    )[0]

SLOT_EVENT_NAMES = {
    "normal": "通常営業",
    "flower": "フラワーデー",
    "hot": "激熱イベント",
    "super_hot": "超激熱イベント"
}

ACTIVE_MACHINES = {}

# ユーザーごとの最後のスロットメッセージ
# user_id -> {"machine_id": int, "message": discord.Message}
LAST_SLOT_MESSAGES = {}

def _get_slot_font(size: int):
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _draw_slot_machine(
    reels,
    remaining_pixels=(0.0, 0.0, 0.0)
):
    """スロット画像を1フレーム生成する。remaining_pixelsは停止までの残り移動量。"""
    width = 400
    height = 170
    reel_w = 76
    reel_h = 120
    gap = 20
    number_gap = 44
    start_x = (width - (reel_w * 3 + gap * 2)) // 2
    start_y = 25
    center_y = reel_h // 2

    image = Image.new("RGB", (width, height), (15, 15, 15))
    draw = ImageDraw.Draw(image)
    font = _get_slot_font(36)

    for i in range(3):
        x = start_x + i * (reel_w + gap)

        # リールの外枠
        draw.rounded_rectangle(
            (x, start_y, x + reel_w, start_y + reel_h),
            radius=10,
            fill=(250, 250, 250),
            outline=(120, 120, 120),
            width=2
        )

        # リール内だけに描画して、枠外へ数字が出ないようにする
        reel_layer = Image.new(
            "RGBA",
            (reel_w, reel_h),
            (255, 255, 255, 0)
        )
        reel_draw = ImageDraw.Draw(reel_layer)

        remaining = max(0.0, float(remaining_pixels[i]))
        passed_symbols = int(remaining // number_gap)
        offset = remaining % number_gap

        # remaining=0 のとき、指定された結果が中央にぴったり止まる
        center_number = ((int(reels[i]) + passed_symbols - 1) % 9) + 1

        for position in range(-4, 5):
            number = ((center_number + position - 1) % 9) + 1
            y = center_y + position * number_gap - offset          
            text = str(number)
            box = reel_draw.textbbox((0, 0), text, font=font)
            text_w = box[2] - box[0]
            text_h = box[3] - box[1]

            reel_draw.text(
                (
                    reel_w // 2 - text_w // 2,
                    int(y - text_h // 2)
                ),
                text,
                fill=(0, 0, 0),
                font=font
            )

        image.paste(reel_layer, (x, start_y), reel_layer)

    # 中央の当たりライン
    line_y = start_y + reel_h // 2
    draw.line((20, line_y, 48, line_y), fill=(255, 215, 0), width=3)
    draw.line((352, line_y, 380, line_y), fill=(255, 215, 0), width=3)

    return image


def create_slot_frame(reels):
    """停止結果をPNGで返す。"""
    image = _draw_slot_machine(reels, (0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    buffer.seek(0)
    return buffer


def create_spinning_slot_gif(reels):
    """
    高速回転→徐々に減速→左・中央・右の順で停止するGIFを生成する。
    """
    frames = []
    durations = []

    total_frames = 32
    stop_frames = (18, 24, 30)
    travel_symbols = (10, 13, 16)
    number_gap = 44

    for frame_index in range(total_frames):
        remaining_values = []

        for reel_index in range(3):
            stop_frame = stop_frames[reel_index]
            total_distance = (
                travel_symbols[reel_index] * number_gap
            )

            if frame_index >= stop_frame:
                remaining = 0.0
            else:
                progress = (
                    frame_index / max(1, stop_frame - 1)
                )

                remaining = (
                    total_distance
                    * ((1.0 - progress) ** 3)
                )

                if stop_frame - frame_index <= 4:
                    remaining *= (
                        stop_frame - frame_index
                    ) / 4

            remaining_values.append(remaining)

        frame = _draw_slot_machine(
            reels,
            tuple(remaining_values)
        )

        frame = frame.convert(
            "P",
            palette=Image.Palette.ADAPTIVE,
            colors=48
        )

        frames.append(frame)

        if frame_index < 12:
            duration = 40
        elif frame_index < 21:
            duration = 50
        elif frame_index < 29:
            duration = 70
        else:
            duration = 100

        durations.append(duration)

    final_frame = _draw_slot_machine(
        reels,
        (0, 0, 0)
    ).convert(
        "P",
        palette=Image.Palette.ADAPTIVE,
        colors=48
    )

    for _ in range(2):
        frames.append(final_frame.copy())
        durations.append(100)

    buffer = io.BytesIO()

    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        disposal=2,
        optimize=True
    )

    buffer.seek(0)
    return buffer
    
def judge_slot_result(
    reels: list[int],
    bet: int,
    hana_lamp: bool = False
):
    first, second, third = reels

    # 3つ揃い
    if first == second == third:
        if first == 7:
            return {
                "type": "jackpot",
                "payout": bet * 100,
                "prize": bet * 100,
                "cashback": 0,
                "text": "777 ジャックポット！"
            }

        multiplier = THREE_MATCH_MULTIPLIERS[first]

        # 倍率分の賞金
        prize = int(bet * multiplier)

        if hana_lamp:
            prize *= 5

        # 3揃い固定ボーナス
        three_match_bonus = 200

        # 掛け金半額返却
        cashback = bet // 2

        # 最終配当
        payout = prize + three_match_bonus + cashback

        if hana_lamp:
            result_text = (
                f"{first}が3つ揃い・{multiplier:g}倍\n"
                f"🌸 花ランプ：5倍\n"
                f"最終倍率：{multiplier * 5:g}倍\n"
                f"賞金：{prize:,}フラワー\n"
                f"3揃いボーナス：+{three_match_bonus:,}フラワー\n"
                f"掛け金返却：{cashback:,}フラワー"
            )
        else:
            result_text = (
                f"{first}が3つ揃い・{multiplier:g}倍\n"
                f"賞金：{prize:,}フラワー\n"
                f"3揃いボーナス：+{three_match_bonus:,}フラワー\n"
                f"掛け金返却：{cashback:,}フラワー"
            )

        return {
            "type": "three",
            "payout": payout,
            "prize": prize,
            "bonus": three_match_bonus,
            "cashback": cashback,
            "text": result_text
        }

    # 2つ揃い
    matched_number = None

    if first == second:
        matched_number = first
    elif first == third:
        matched_number = first
    elif second == third:
        matched_number = second

    if matched_number is not None:
        multiplier = TWO_MATCH_MULTIPLIERS[matched_number]

        # 倍率分の賞金
        prize = int(bet * multiplier)
        
        if hana_lamp:
            prize *= 5

        # 掛け金半額返却
        cashback = bet // 2

        # 賞金＋掛け金半額返却
        payout = prize + cashback

        return {
            "type": "two",
            "payout": payout,
            "prize": prize,
            "cashback": cashback,
            "text": (
                f"{matched_number}が2つ揃い・{multiplier:g}倍\n"
                f"賞金：{prize:,}フラワー\n"
                f"掛け金返却：{cashback:,}フラワー"
            )
        }

    return {
        "type": "lose",
        "payout": 0,
        "prize": 0,
        "cashback": 0,
        "text": "ハズレ"
    }
    
INTRO_TEMPLATE = """【名前】
【年齢】
【好きなタイプ】
【嫌いなタイプ】
【趣味】
【一言】"""

intents = discord.Intents.default()
intents.voice_states = True
intents.members = True
intents.message_content = True

app = Flask(__name__)

@app.route("/")

def home():
    return "Bot is alive!"

def run_web():
    app.run(host="0.0.0.0", port=10000)

def keep_alive():
    Thread(target=run_web).start()

bot = commands.Bot(command_prefix="!", intents=intents)
JST = pytz.timezone("Asia/Tokyo")


@tasks.loop(
    time=time(
        hour=9,
        minute=0,
        tzinfo=JST
    )
)
async def daily_slot_setting_update():
    try:
        await asyncio.to_thread(
            generate_slot_settings,
            "normal",
            True
        )

        print(
            "毎朝9時の通常営業設定を生成しました",
            flush=True
        )

    except Exception as e:
        print(
            "DAILY SLOT SETTING ERROR:",
            repr(e),
            flush=True
        )


@daily_slot_setting_update.before_loop
async def before_daily_slot_setting_update():
    await bot.wait_until_ready()

# 使用中のスロット台
# {台番号: ユーザーID}
ACTIVE_MACHINES = {}

class BetModal(discord.ui.Modal, title="BET金額を変更"):

    bet = discord.ui.TextInput(
        label="BET金額",
        placeholder="100～100000",
        default="1000",
        required=True
    )

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.bet.default = str(view.bet)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            value = int(self.bet.value)

            if value < 10:
                await interaction.response.send_message(
                    "BETは10フラワー以上にしてください。",
                    ephemeral=True
                )
                return

            if value > 100000:
                await interaction.response.send_message(
                    "100000フラワー以下で入力してください。",
                    ephemeral=True
                )
                return

            self.view.bet = value

            embed = interaction.message.embeds[0]

            embed.description = (
                f"プレイヤー：{interaction.user.mention}\n"
                f"BET：**{self.view.bet:,}フラワー**"
            )

            await interaction.response.edit_message(
                embed=embed,
                view=self.view
            )

        except ValueError:
            await interaction.response.send_message(
                "数字で入力してください。",
                ephemeral=True
            )    

class SlotMachineView(discord.ui.View):
    def __init__(self, owner_id: int, machine_id: int, bet: int):
        super().__init__(timeout=300)

        self.owner_id = owner_id
        self.machine_id = machine_id
        self.bet = bet
        self.running = False

    async def on_timeout(self):
        if ACTIVE_MACHINES.get(self.machine_id) == self.owner_id:
            ACTIVE_MACHINES.pop(self.machine_id, None)

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "このスロット台は他のユーザーが操作中です。",
                ephemeral=True
            )
            return False

        return True

    @discord.ui.button(
        label="スロットSTART",
        style=discord.ButtonStyle.green,
        row=0
    )
    async def start_slot(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        # Discordへ最優先で応答
        try:
            await interaction.response.defer()
        except discord.NotFound:
            print(
                "SLOT INTERACTION EXPIRED: 応答期限切れ",
                flush=True
            )
            return

        # すでに回転中の場合
        if self.running:
            try:
                await interaction.followup.send(
                    "すでに回転中です。",
                    ephemeral=True
                )
            except discord.NotFound:
                pass

            return

        self.running = True

        try:
            balance_res = await asyncio.to_thread(
                lambda: supabase.table("coins")
                .select("*")
                .eq("user_id", interaction.user.id)
                .execute()
            )

            current_flower = (
                balance_res.data[0]["coins"]
                if balance_res.data
                else 0
            )
            
            if current_flower < self.bet:
                self.running = False

                await interaction.followup.send(
                    f"フラワーが足りません。\n"
                    f"必要：**{self.bet:,}フラワー**\n"
                    f"現在：**{current_flower:,}フラワー**",
                    ephemeral=True
                )
                return

            after_bet = current_flower - self.bet

            await asyncio.to_thread(
                lambda: supabase.table("coins").upsert({
                    "user_id": interaction.user.id,
                    "coins": after_bet,
                    "updated_at": str(get_today())
                }).execute()
            )
            
            # この台の最新設定を取得
            setting_date = get_slot_setting_date()

            machine_res = await asyncio.to_thread(
                lambda: supabase.table("slot_machine_settings")
                .select("setting")
                .eq("machine_id", self.machine_id)
                .eq("setting_date", setting_date)
                .limit(1)
                .execute()
            )

            # 設定が見つからなければ設定1として扱う
            if machine_res.data:
                setting = int(machine_res.data[0]["setting"])
            else:
                setting = 1

            rates = SETTING_RATES.get(
                setting,
                SETTING_RATES[1]
            )

            two_rate = rates["two"]
            three_rate = rates["three"]

            JACKPOT_RATE = 0.0001   # 777：約1/10,000
            HANA_RATE = 1 / 299

            hana_lamp = False

            # 1回の乱数で抽選結果を決定
            roll = random.random()

            jackpot_border = JACKPOT_RATE
            hana_border = jackpot_border + HANA_RATE
            three_border = hana_border + three_rate
            two_border = three_border + two_rate

            if roll < jackpot_border:
                # 777
                reels = [7, 7, 7]

            elif roll < hana_border:
                # ハナランプ付き3揃い
                hana_lamp = True
                
                symbol = choose_three_match_symbol()

                reels = [symbol, symbol, symbol]

            elif roll < three_border:
                # 通常3揃い（777以外）
                
                symbol = choose_three_match_symbol()
                
                reels = [symbol, symbol, symbol]

            elif roll < two_border:
                # 2揃い
                
                same_symbol = choose_two_match_symbol()

                different_symbols = [
                    number
                    for number in range(1, 10)
                    if number != same_symbol
                ]

                different_symbol = random.choice(
                    different_symbols
                )

                reels = random.choice([
                    [same_symbol, same_symbol, different_symbol],
                    [same_symbol, different_symbol, same_symbol],
                    [different_symbol, same_symbol, same_symbol]
                ])

            else:
                # ハズレ（3つとも違う）
                reels = random.sample(
                    range(1, 10),
                    3
                )
                
            def reel_box(a, b, c):
                return (
                    "```text\n"
                    "┏━━━━━━━━━━━┓\n"
                    f"┃ {a} │ {b} │ {c} ┃\n"
                    "┗━━━━━━━━━━━┛\n"
                    "```"
                )
                
            if hana_lamp:
                lamp_text = (
                    "🌼━━━━━━━━━━━━🌼\n"
                    "✨ ハナランプ点灯！ ✨\n"
                    "🌼━━━━━━━━━━━━🌼\n\n"
                )
            else:
                lamp_text = ""
                
            spin_embed = discord.Embed(
                title=f"スロットマシン #{self.machine_id}",
                description=(
                    f"プレイヤー：{interaction.user.mention}\n"
                    f"BET：**{self.bet:,}フラワー**\n\n"
                    f"{lamp_text}"
                    f"{reel_box('?', '?', '?')}\n"
                    "リール回転中..."
                ),
                color=discord.Color.gold()
            )
            
            spin_embed.set_thumbnail(
                url=interaction.user.display_avatar.url
            )

            spin_embed.set_image(
                url="attachment://slot.gif"
            )
            
            spin_gif = await asyncio.to_thread(
                create_spinning_slot_gif,
                reels
            )       
            
            await interaction.edit_original_response(
                embed=spin_embed,
                attachments=[
                    discord.File(
                        spin_gif,
                        filename="slot.gif"
                    )
                ],
                view=None
            )

            # GIFの再生が終わるまで待つ
            await asyncio.sleep(3.0)

            result = judge_slot_result(
                reels,
                self.bet,
                hana_lamp
            )

            payout = result["payout"]
            final_flower = after_bet + payout
            profit = payout - self.bet

            stats_res = await asyncio.to_thread(
                lambda: supabase.table("slot_stats")
                .select("total_won")
                .eq("user_id", interaction.user.id)
                .limit(1)
                .execute()
            )

            current_total = (
                int(stats_res.data[0]["total_won"])
                if stats_res.data
                else 0
            )

            await asyncio.to_thread(
                lambda: supabase.table("slot_stats").upsert({
                    "user_id": interaction.user.id,
                    "total_won": current_total + payout,
                    "updated_at": str(get_today())
                }).execute()
            )            

            supabase.table("coins").upsert({
                "user_id": interaction.user.id,
                "coins": final_flower,
                "updated_at": str(get_today())
            }).execute()
            
            if result["type"] == "lose":
                title = f"LOSE - マシン #{self.machine_id}"
                color = discord.Color.red()
            elif result["type"] == "two":
                title = f"WIN - マシン #{self.machine_id}"
                color = discord.Color.blue()
            elif result["type"] == "three":
                title = f"BIG WIN - マシン #{self.machine_id}"
                color = discord.Color.green()
            else:
                title = f"JACKPOT - マシン #{self.machine_id}"
                color = discord.Color.gold()

            result_image = create_slot_frame(reels)

            result_embed = discord.Embed(
                
                title=title,
                description=(
                    f"プレイヤー：{interaction.user.mention}\n"
                    f"BET：**{self.bet:,}フラワー**\n\n"
                    f"{lamp_text}"
                    f"{reel_box(reels[0], reels[1], reels[2])}\n"
                    f"結果：**{result['text']}**\n\n"
                    f"配当：**{payout:,}フラワー**\n"
                    f"損益：**{profit:+,}フラワー**\n"
                    f"所持フラワー："
                    f"**{final_flower:,}フラワー**"
                ),
                color=color
            )          
            
            result_embed.set_thumbnail(
                url=interaction.user.display_avatar.url
            )

            result_embed.set_image(
                url="attachment://slot.png"
            )

            await interaction.edit_original_response(
                embed=result_embed,
                attachments=[
                    discord.File(
                        result_image,
                        filename="slot.png"
                    )
                ],
                view=SlotMachineView(
                    owner_id=self.owner_id,
                    machine_id=self.machine_id,
                    bet=self.bet
                )
            )
            
        except Exception as e:
            import traceback

            error = traceback.format_exc()
            print(error)

            try:
                await interaction.followup.send(
                    f"```py\n{error}\n```",
                    ephemeral=True
                )
            except Exception:
                pass

        finally:
            self.running = False
            
    @discord.ui.button(
        label="BET変更",
        style=discord.ButtonStyle.gray,
        emoji="💰",
        row=0
    )
    async def change_bet(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.send_modal(
            BetModal(self)
        )

    @discord.ui.button(
        label="台情報を見る",
        style=discord.ButtonStyle.blurple,
        row=0
    )
    async def machine_info(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        embed = discord.Embed(
            title=f"📄 マシン #{self.machine_id:03} 情報",
            description=(
                "この台の設定情報を購入できます。\n\n"
                f"価格：**{SLOT_INFO_PRICE:,}フラワー**"
            ),
            color=0x5865F2
        )

        await interaction.response.send_message(
            embed=embed,
            view=SlotInfoView(
                machine_id=self.machine_id,
                owner_id=interaction.user.id
            ),
            ephemeral=True,
            delete_after=30
        )

    @discord.ui.button(
        label="台を離れる",
        style=discord.ButtonStyle.red,
        row=0
    )
    async def leave_machine(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        if self.running:
            await interaction.response.send_message(
                "回転中は台から離れられません。",
                ephemeral=True
            )
            return

        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "この台を離れられるのは着席中のユーザーだけです。",
                ephemeral=True
            )
            return

        if ACTIVE_MACHINES.get(self.machine_id) == self.owner_id:
            ACTIVE_MACHINES.pop(self.machine_id, None)

        leave_embed = discord.Embed(
            title=f"スロットマシン #{self.machine_id:03}",
            description=(
                f"{interaction.user.mention} が台を離れました。\n\n"
                "台の状態：**空席**"
            ),
            color=discord.Color.light_grey()
        )

        await interaction.response.edit_message(
            embed=leave_embed,
            attachments=[],
            view=None
        )

        self.stop()

class SlotInfoView(discord.ui.View):
    def __init__(self, machine_id: int, owner_id: int):
        super().__init__(timeout=30)

        self.machine_id = machine_id
        self.owner_id = owner_id

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "この情報画面は他のユーザー用です。",
                ephemeral=True
            )
            return False

        return True

    @discord.ui.button(
        label="1000フラワーで購入",
        style=discord.ButtonStyle.green
    )
    async def purchase_info(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.defer(ephemeral=True)

        try:
            setting_date = get_slot_setting_date()

            setting_res = await asyncio.to_thread(
                lambda: supabase.table(
                    "slot_machine_settings"
                ).select(
                    "setting"
                ).eq(
                    "machine_id",
                    self.machine_id
                ).eq(
                    "setting_date",
                    setting_date
                ).limit(1).execute()
            )

            if not setting_res.data:
                await interaction.edit_original_response(
                    content="この台の本日設定が見つかりませんでした。",
                    embed=None,
                    view=None
                )
                return

            machine_setting = int(
                setting_res.data[0]["setting"]
            )

            purchase_res = await asyncio.to_thread(
                lambda: supabase.table(
                    "slot_info_purchases"
                ).select(
                    "info_level"
                ).eq(
                    "user_id",
                    interaction.user.id
                ).eq(
                    "machine_id",
                    self.machine_id
                ).eq(
                    "setting_date",
                    setting_date
                ).limit(1).execute()
            )

            if purchase_res.data:
                embed = discord.Embed(
                    title=f"📄 マシン #{self.machine_id:03} 台情報",
                    description=(
                        "🎯 **設定が確定しました。**\n\n"
                        f"この台の設定は……\n"
                        f"# 設定{machine_setting}"
                    ),
                    color=discord.Color.gold()
                )

                embed.set_footer(
                    text="この情報は購入済みです"
                )

                await interaction.edit_original_response(
                    embed=embed,
                    view=None
                )
                return

            balance_res = await asyncio.to_thread(
                lambda: supabase.table(
                    "coins"
                ).select(
                    "coins"
                ).eq(
                    "user_id",
                    interaction.user.id
                ).limit(1).execute()
            )

            current_flower = (
                int(balance_res.data[0]["coins"])
                if balance_res.data
                else 0
            )

            if current_flower < SLOT_INFO_PRICE:
                await interaction.edit_original_response(
                    content=(
                        "フラワーが足りません。\n"
                        f"必要：**{SLOT_INFO_PRICE:,}フラワー**\n"
                        f"現在：**{current_flower:,}フラワー**"
                    ),
                    embed=None,
                    view=None
                )
                return

            new_flower = current_flower - SLOT_INFO_PRICE

            await asyncio.to_thread(
                lambda: supabase.table("coins").upsert({
                    "user_id": interaction.user.id,
                    "coins": new_flower,
                    "updated_at": str(get_today())
                }).execute()
            )

            await asyncio.to_thread(
                lambda: supabase.table(
                    "slot_info_purchases"
                ).upsert({
                    "user_id": interaction.user.id,
                    "machine_id": self.machine_id,
                    "info_level": 1,
                    "setting_date": setting_date,
                    "updated_at": datetime.now(JST).isoformat()
                }).execute()
            )

            embed = discord.Embed(
                title=f"📄 マシン #{self.machine_id:03} 台情報",
                description=(
                    "🎯 **設定が確定しました。**\n\n"
                    f"この台の設定は……\n"
                    f"# 設定{machine_setting}"
                ),
                color=discord.Color.gold()
            )

            embed.add_field(
                name="購入情報",
                value=(
                    f"支払い：**{SLOT_INFO_PRICE:,}フラワー**\n"
                    f"残高：**{new_flower:,}フラワー**"
                ),
                inline=False
            )

            embed.set_footer(
                text="本日の台情報として保存されました"
            )

            await interaction.edit_original_response(
                embed=embed,
                view=None
            )

        except Exception as e:
            print(
                "SLOT INFO PURCHASE ERROR:",
                repr(e),
                flush=True
            )

            await interaction.edit_original_response(
                content="台情報の購入中にエラーが発生しました。",
                embed=None,
                view=None
            )

class SlotSettingAdminView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ) -> bool:
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "このパネルは運営専用です。",
                ephemeral=True
            )
            return False

        return True

    async def apply_event(
        self,
        interaction: discord.Interaction,
        event_type: str
    ):
        
        await interaction.response.defer(ephemeral=True)

        try:
            generate_slot_settings(
                event_type=event_type,
                force=True
            )

            distribution = SLOT_EVENT_DISTRIBUTIONS[event_type]

            text = "\n".join(
                f"設定{setting}：{count}台"
                for setting, count in distribution.items()
            )

            embed = discord.Embed(
                title="本日のスロット設定を更新しました",
                description=(
                    f"営業タイプ："
                    f"**{SLOT_EVENT_NAMES[event_type]}**\n\n"
                    f"{text}\n\n"
                    "既存の本日分設定は上書きされました。"
                ),
                color=0xD4AF37
            )

            await interaction.followup.send(
                embed=embed,
                ephemeral=True
            )

        except Exception as e:
            print(
                "SLOT ADMIN SETTING ERROR:",
                repr(e),
                flush=True
            )

            await interaction.followup.send(
                "設定更新中にエラーが発生しました。",
                ephemeral=True
            )

    @discord.ui.button(
        label="通常営業",
        style=discord.ButtonStyle.gray,
        row=0
    )
    async def normal_event(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await self.apply_event(interaction, "normal")

    @discord.ui.button(
        label="フラワーデー",
        style=discord.ButtonStyle.blurple,
        row=0
    )
    async def flower_event(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await self.apply_event(interaction, "flower")

    @discord.ui.button(
        label="激熱イベント",
        style=discord.ButtonStyle.red,
        row=1
    )
    async def hot_event(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await self.apply_event(interaction, "hot")

    @discord.ui.button(
        label="超激熱イベント",
        style=discord.ButtonStyle.green,
        row=1
    )
    async def super_hot_event(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await self.apply_event(interaction, "super_hot")
        
    @discord.ui.button(
        label="📊 設定一覧",
        style=discord.ButtonStyle.gray,
        row=2
    )
    async def show_settings(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.defer(ephemeral=True)

        try:
            setting_date = get_slot_setting_date()

            res = supabase.table(
                "slot_machine_settings"
            ).select(
                "machine_id, setting"
            ).eq(
                "setting_date",
                setting_date
            ).execute()

            if not res.data:
                await interaction.followup.send(
                    "本日のスロット設定はまだ生成されていません。",
                    ephemeral=True
                )
                return

            settings = {
                1: [],
                2: [],
                3: [],
                4: [],
                5: [],
                6: []
            }

            for row in res.data:
                setting = int(row["setting"])
                machine_id = int(row["machine_id"])

                settings[setting].append(
                    f"{machine_id:03}"
                )

            for machine_list in settings.values():
                machine_list.sort()

            event_res = supabase.table(
                "slot_event"
            ).select(
                "event_type"
            ).eq(
                "event_date",
                setting_date
            ).limit(1).execute()

            event_type = (
                event_res.data[0]["event_type"]
                if event_res.data
                else "normal"
            )

            if event_type not in SLOT_EVENT_DISTRIBUTIONS:
                event_type = "normal"

            distribution = SLOT_EVENT_DISTRIBUTIONS[event_type]

            embed = discord.Embed(
                title="📊 本日の高設定",
                description=(
                    f"**{SLOT_EVENT_NAMES[event_type]}**"
                ),
                color=0xD4AF37
            )

            embed.add_field(
                name="👑 設定6",
                value=(
                    "・".join(settings[6])
                    if settings[6]
                    else "なし"
                ),
                inline=False
            )

            embed.add_field(
                name="⭐ 設定5",
                value=(
                    "・".join(settings[5])
                    if settings[5]
                    else "なし"
                ),
                inline=False
            )

            embed.add_field(
                name="━━━━━━━━━━━━━━",
                value=(
                    "📈 **設定分布**\n\n"
                    f"設定1：{distribution[1]}台\n"
                    f"設定2：{distribution[2]}台\n"
                    f"設定3：{distribution[3]}台\n"
                    f"設定4：{distribution[4]}台\n"
                    f"設定5：{distribution[5]}台\n"
                    f"設定6：{distribution[6]}台"
                ),
                inline=False
            )

            await interaction.followup.send(
                embed=embed,
                ephemeral=True
            )

        except Exception as e:
            print(
                "SHOW SETTINGS ERROR:",
                repr(e),
                flush=True
            )

            await interaction.followup.send(
                "設定一覧の取得中にエラーが発生しました。",
                ephemeral=True
            )
class SlotMachineButton(discord.ui.Button):
    def __init__(
        self,
        machine_id: int,
        owner_id: int,
        bet: int,
        row: int
    ):
        is_occupied = machine_id in ACTIVE_MACHINES

        super().__init__(
            label=f"{machine_id:03}",
            style=(
                discord.ButtonStyle.red
                if is_occupied
                else discord.ButtonStyle.green
            ),
            disabled=is_occupied,
            row=row
        )

        self.machine_id = machine_id
        self.owner_id = owner_id
        self.bet = bet
        
    async def callback(
        self,
        interaction: discord.Interaction
    ):
        # 押した瞬間にほかの人が確保していないか再確認
        current_owner = ACTIVE_MACHINES.get(self.machine_id)

        if current_owner is not None:
            await interaction.response.send_message(
                "この台は現在ほかのユーザーが遊技中です。",
                ephemeral=True
            )
            return

        # すでに別の台を使っていないか確認
        owned_machine = next(
            (
                machine_id
                for machine_id, user_id in ACTIVE_MACHINES.items()
                if user_id == interaction.user.id
            ),
            None
        )

        if owned_machine is not None:
            await interaction.response.send_message(
                f"すでにマシン #{owned_machine:03} を使用中です。\n"
                "先に現在の台から離れてください。",
                ephemeral=True
            )
            return

        # 台を確保
        ACTIVE_MACHINES[self.machine_id] = interaction.user.id

        embed = discord.Embed(
            title=f"スロットマシン #{self.machine_id:03}",
            description=(
                f"**プレイヤー**\n"
                f"{interaction.user.mention}\n\n"
                f"**BET**\n"
                f"{self.bet:,}フラワー\n\n"
                f"**台情報**\n"
                f"未購入"
            ),
            color=0xD4AF37
        )
        embed.set_thumbnail(
            url=interaction.user.display_avatar.url
        )

        try:
            slot = LAST_SLOT_MESSAGES.get(interaction.user.id)

            # 同じ台なら前回メッセージを再利用
            if (
                slot is not None
                and slot["machine_id"] == self.machine_id
            ):
                try:
                    await interaction.response.defer()

                    await slot["message"].edit(
                        embed=embed,
                        attachments=[],
                        view=SlotMachineView(
                            owner_id=interaction.user.id,
                            machine_id=self.machine_id,
                            bet=self.bet
                        )
                    )

                    return

                except (discord.NotFound, discord.HTTPException):
                    LAST_SLOT_MESSAGES.pop(
                        interaction.user.id,
                        None
                    )

            # 初回、または別の台
            await interaction.response.send_message(
                embed=embed,
                view=SlotMachineView(
                    owner_id=interaction.user.id,
                    machine_id=self.machine_id,
                    bet=self.bet
                )
            )

            msg = await interaction.original_response()

            LAST_SLOT_MESSAGES[interaction.user.id] = {
                "machine_id": self.machine_id,
                "message": msg
            }
            
        except Exception:
            # メッセージ送信に失敗したら台を開放
            if ACTIVE_MACHINES.get(self.machine_id) == interaction.user.id:
                ACTIVE_MACHINES.pop(self.machine_id, None)

            raise

class SlotMachineSelectView(discord.ui.View):
    def __init__(
        self,
        owner_id: int,
        bet: int,
        page: int = 1
    ):
        super().__init__(timeout=300)

        self.owner_id = owner_id
        self.bet = bet
        self.page = page

        start = (page - 1) * 16 + 1
        end = min(start + 15, 100)

        for index, machine_id in enumerate(range(start, end + 1)):
            button_row = index // 4
            
            self.add_item(
                SlotMachineButton(
                    machine_id=machine_id,
                    owner_id=owner_id,
                    bet=bet,
                    row=button_row
                )
            )

        self.prev_page.disabled = page <= 1
        self.next_page.disabled = page >= 7

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "この台選択パネルは他のユーザー用です。",
                ephemeral=True
            )
            return False

        return True

    def create_embed(self) -> discord.Embed:
        start = (self.page - 1) * 16 + 1
        end = min(start + 15, 100)

        embed = discord.Embed(
            title="Flower Casino",
            description=(
                f"BET：**{self.bet:,}フラワー**\n"
                f"台番号：**#{start:03} ～ #{end:03}**\n\n"
                "緑：空席　赤：使用中"
            ),
            color=0xD4AF37
        )
        
        embed.set_footer(
            text=f"{self.page} / 7"
        )

        return embed

    @discord.ui.button(
        label="前へ",
        style=discord.ButtonStyle.gray,
        row=4
    )
    async def prev_page(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        if self.page <= 1:
            await interaction.response.send_message(
                "これ以上前のページはありません。",
                ephemeral=True
            )
            return

        new_view = SlotMachineSelectView(
            owner_id=self.owner_id,
            bet=self.bet,
            page=self.page - 1
        )

        await interaction.response.edit_message(
            embed=new_view.create_embed(),
            view=new_view
        )

    @discord.ui.button(
        label="次へ",
        style=discord.ButtonStyle.gray,
        row=4
    )
    async def next_page(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        if self.page >= 7:
            await interaction.response.send_message(
                "これ以上次のページはありません。",
                ephemeral=True
            )
            return

        new_view = SlotMachineSelectView(
            owner_id=self.owner_id,
            bet=self.bet,
            page=self.page + 1
        )

        await interaction.response.edit_message(
            embed=new_view.create_embed(),
            view=new_view
        )

@bot.tree.command(
    name="スロット",
    description="台を選んでスロットを遊ぶ",
    guild=discord.Object(id=GUILD_ID)
)
async def slot(
    interaction: discord.Interaction,
    bet: int
):
    if bet < 10:
        await interaction.response.send_message(
            "BET額は10以上にしてください。",
            ephemeral=True,
            delete_after=30
        )
        return
        
    select_view = SlotMachineSelectView(
        owner_id=interaction.user.id,
        bet=bet,
        page=1
    )

    await interaction.response.send_message(
        embed=select_view.create_embed(),
        view=select_view,
        ephemeral=True,
        delete_after=30
    )

@bot.tree.command(
    name="スロットランキング",
    description="スロットの総獲得フラワーランキング",
    guild=discord.Object(id=GUILD_ID)
)
async def slot_ranking(
    interaction: discord.Interaction
):
    await interaction.response.defer()

    try:
        res = await asyncio.to_thread(
            lambda: supabase.table("slot_stats")
            .select("user_id, total_won")
            .order("total_won", desc=True)
            .limit(10)
            .execute()
        )

        if not res.data:
            await interaction.followup.send(
                "まだスロットランキングの記録がありません。"
            )
            return

        medals = [
            "🥇", "🥈", "🥉",
            "4️⃣", "5️⃣", "6️⃣",
            "7️⃣", "8️⃣", "9️⃣", "🔟"
        ]

        ranking_lines = []

        for index, row in enumerate(res.data):
            user_id = int(row["user_id"])
            total_won = int(row["total_won"])

            member = interaction.guild.get_member(user_id)

            if member:
                display_name = member.display_name
            else:
                display_name = f"ユーザー不明（{user_id}）"

            ranking_lines.append(
                f"{medals[index]} **{display_name}**\n"
                f"　{total_won:,}フラワー"
            )

        embed = discord.Embed(
            title="🏆 スロット総獲得ランキング",
            description="\n\n".join(ranking_lines),
            color=discord.Color.gold()
        )

        embed.set_footer(
            text="スロットで獲得した配当の累計"
        )

        await interaction.followup.send(
            embed=embed
        )

    except Exception as e:
        print(
            "SLOT RANKING ERROR:",
            repr(e),
            flush=True
        )

        await interaction.followup.send(
            "ランキング取得中にエラーが発生しました。"
        )
    
class ProfileModal(Modal):

    def __init__(self, profile=None):

        super().__init__(title="自己紹介作成")

        self.name = TextInput(
            label="名前",
            default=profile.get("name", "") if profile else ""
        )

        self.personality = TextInput(
            label="性格と接し方",
            style=discord.TextStyle.paragraph,
            default=profile.get("personality", "") if profile else ""
        )

        self.caution = TextInput(
            label="苦手、絡む時の注意",
            style=discord.TextStyle.paragraph,
            default=profile.get("caution", "") if profile else ""
        )

        self.games = TextInput(
            label="やってるゲーム",
            default=profile.get("games", "") if profile else ""
        )

        self.message = TextInput(
            label="一言",
            style=discord.TextStyle.paragraph,
            default=profile.get("message", "") if profile else ""
        )

        self.add_item(self.name)
        self.add_item(self.personality)
        self.add_item(self.caution)
        self.add_item(self.games)
        self.add_item(self.message)

    async def on_submit(self, interaction: discord.Interaction):

        supabase.table("profiles").upsert({
            "user_id": interaction.user.id,
            "name": str(self.name),
            "personality": str(self.personality),
            "caution": str(self.caution),
            "games": str(self.games),
            "message": str(self.message),
            "updated_at": str(get_today())
        }).execute()
        
        profile_data = supabase.table("profiles").select("*").eq(
            "user_id",
            interaction.user.id
        ).execute()

        profile = profile_data.data[0]
        
        old_profile_message_id = profile.get("profile_message_id")

        if old_profile_message_id:
            try:
                old_message = await interaction.channel.fetch_message(
                    int(old_profile_message_id)
                )
                await old_message.delete()
            except:
                pass

        vc_res = supabase.table("vc_count").select("*").eq(
            "user_id",
            interaction.user.id
        ).execute()

        count = vc_res.data[0]["count"] if vc_res.data else 0

        theme_name = profile.get("theme_color") or "purple"
        theme_color = THEME_COLORS.get(theme_name, 0x8b5cf6)

        embed = discord.Embed(
            title=f"🪪 {interaction.user.display_name} のプロフィール",
            color=theme_color
        )

        embed.description = (
            f"**👤 名前**\n"
            f"{profile.get('name') or '未設定'}\n\n"

            f"**💬 性格と接し方**\n"
            f"{profile.get('personality') or '未設定'}\n\n"

            f"**⚠️ 苦手・絡む時の注意**\n"
            f"{profile.get('caution') or '未設定'}\n\n"

            f"**🎮 やってるゲーム**\n"
            f"{profile.get('games') or '未設定'}\n\n"

            f"**📝 一言**\n"
            f"{profile.get('message') or '未設定'}\n\n"

            f"**🔥 連続出席日数**\n"
            f"{count}日"
        ) 
        
        embed.set_thumbnail(url=interaction.user.display_avatar.url)

        profile_message = await interaction.channel.send(
            embed=embed
        )

        supabase.table("profiles").update({
            "profile_message_id": str(profile_message.id)
        }).eq("user_id", interaction.user.id).execute()

        old_panel_message_id = profile.get("panel_message_id")

        if old_panel_message_id:
            try:
                old_panel = await interaction.channel.fetch_message(
                    int(old_panel_message_id)
                )
                await old_panel.delete()
            except:
                pass

        panel_embed = discord.Embed(
            title="自己紹介生成",
            description="自己紹介の作成・修正、テーマカラー変更ができます。",
            color=theme_color
        )

        panel_message = await interaction.channel.send(
            embed=panel_embed,
            view=ProfileView()
        )

        supabase.table("profiles").update({
            "panel_message_id": str(panel_message.id)
        }).eq("user_id", interaction.user.id).execute() 

        await interaction.response.send_message(
            "✅ プロフィールを更新しました！",
            ephemeral=True
        ) 
        
class ProfileView(View):
    def __init__(self):
        super().__init__(timeout=None)

    async def save_theme(self, interaction: discord.Interaction, color_name: str):
        await ThemeView().save_theme(interaction, color_name)

    @discord.ui.button(label="自己紹介作成", style=discord.ButtonStyle.green)
    async def create_profile(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(ProfileModal())

    @discord.ui.button(label="修正する", style=discord.ButtonStyle.blurple)
    async def edit_profile(self, interaction: discord.Interaction, button: Button):
        res = supabase.table("profiles").select("*").eq("user_id", interaction.user.id).execute()

        profile = res.data[0] if res.data else {}

        await interaction.response.send_modal(ProfileModal(profile))
    @discord.ui.button(label="🟣 紫", style=discord.ButtonStyle.gray, row=1)
    async def purple_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "purple")
        
    @discord.ui.button(label="🩷 ピンク", style=discord.ButtonStyle.gray, row=1)
    async def pink_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "pink")

    @discord.ui.button(label="🔵 水色", style=discord.ButtonStyle.gray, row=1)
    async def blue_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "blue")

    @discord.ui.button(label="🟢 緑", style=discord.ButtonStyle.gray, row=1)
    async def green_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "green")

    @discord.ui.button(label="⚫ 黒", style=discord.ButtonStyle.gray, row=1)
    async def black_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "black")

    @discord.ui.button(label="🔴 赤", style=discord.ButtonStyle.gray, row=2)
    async def red_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "red")

    @discord.ui.button(label="🟠 オレンジ", style=discord.ButtonStyle.gray, row=2)
    async def orange_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "orange")

    @discord.ui.button(label="🟡 黄色", style=discord.ButtonStyle.gray, row=2)
    async def yellow_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "yellow")

    @discord.ui.button(label="⚪ 白", style=discord.ButtonStyle.gray, row=2)
    async def white_theme(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "white")
        
THEME_COLORS = {
    "purple": 0x8b5cf6,
    "pink": 0xff5fa2,
    "blue": 0x38bdf8,
    "green": 0x22c55e,
    "black": 0x2f3136,
    "red": 0xef4444,
    "orange": 0xf97316,
    "yellow": 0xfacc15,
    "white": 0xffffff,
}

class ThemeView(View):
    def __init__(self):
        super().__init__(timeout=None)
           
    async def save_theme(self, interaction: discord.Interaction, color_name: str):
        supabase.table("profiles").update({
            "theme_color": color_name
        }).eq("user_id", interaction.user.id).execute()

        profile_data = supabase.table("profiles").select("*").eq(
            "user_id",
            interaction.user.id
        ).execute()

        if not profile_data.data:
            await interaction.response.send_message(
                "先に自己紹介を作成してください！",
                ephemeral=True
            )
            return

        profile = profile_data.data[0]

        old_profile_message_id = profile.get("profile_message_id")

        if old_profile_message_id:
            try:
                old_message = await interaction.channel.fetch_message(
                    int(old_profile_message_id)
                )
                await old_message.delete()
            except:
                pass

        vc_res = supabase.table("vc_count").select("*").eq(
            "user_id",
            interaction.user.id
        ).execute()

        count = vc_res.data[0]["count"] if vc_res.data else 0

        theme_color = THEME_COLORS.get(color_name, 0x8b5cf6)

        embed = discord.Embed(
            title=f"🪪 {interaction.user.display_name} のプロフィール",
            color=theme_color
        )

        embed.description = (
            f"**👤 名前**\n"
            f"{profile.get('name') or '未設定'}\n\n"
            f"**💬 性格と接し方**\n"
            f"{profile.get('personality') or '未設定'}\n\n"
            f"**⚠️ 苦手・絡む時の注意**\n"
            f"{profile.get('caution') or '未設定'}\n\n"
            f"**🎮 やってるゲーム**\n"
            f"{profile.get('games') or '未設定'}\n\n"
            f"**📝 一言**\n"
            f"{profile.get('message') or '未設定'}\n\n"
            f"**🔥 連続出席日数**\n"
            f"{count}日"
        )

        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        embed.set_footer(text=f"User ID: {interaction.user.id}")

        profile_message = await interaction.channel.send(embed=embed)

        supabase.table("profiles").update({
            "profile_message_id": str(profile_message.id)
        }).eq("user_id", interaction.user.id).execute()

        old_panel_message_id = profile.get("panel_message_id")

        if old_panel_message_id:
            try:
                old_panel = await interaction.channel.fetch_message(
                    int(old_panel_message_id)
                )
                await old_panel.delete()
            except:
                pass

        panel_embed = discord.Embed(
            title="自己紹介生成",
            description="自己紹介の作成・修正、テーマカラー変更ができます。",
            color=theme_color
        )

        panel_message = await interaction.channel.send(
            embed=panel_embed,
            view=ProfileView()
        )

        supabase.table("profiles").update({
            "panel_message_id": str(panel_message.id)
        }).eq("user_id", interaction.user.id).execute()

        await interaction.response.send_message(
            f"✅ テーマを {color_name} に設定しました！",
            ephemeral=True
        )

    @discord.ui.button(label="🟣 紫", style=discord.ButtonStyle.gray, row=0)
    async def purple(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "purple")

    @discord.ui.button(label="🩷 ピンク", style=discord.ButtonStyle.gray, row=0)
    async def pink(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "pink")

    @discord.ui.button(label="🔵 水色", style=discord.ButtonStyle.gray, row=0)
    async def blue(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "blue")

    @discord.ui.button(label="🟢 緑", style=discord.ButtonStyle.gray, row=0)
    async def green(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "green")

    @discord.ui.button(label="⚫ 黒", style=discord.ButtonStyle.gray, row=0)
    async def black(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "black")

    @discord.ui.button(label="🔴 赤", style=discord.ButtonStyle.gray, row=1)
    async def red(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "red")

    @discord.ui.button(label="🟠 オレンジ", style=discord.ButtonStyle.gray, row=1)
    async def orange(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "orange")

    @discord.ui.button(label="🟡 黄色", style=discord.ButtonStyle.gray, row=1)
    async def yellow(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "yellow")

    @discord.ui.button(label="⚪ 白", style=discord.ButtonStyle.gray, row=1)
    async def white(self, interaction: discord.Interaction, button: Button):
        await self.save_theme(interaction, "white")

async def give_daily_chat_reward(message: discord.Message):
    user_id = message.author.id
    reward_date = str(get_today())

    try:
        # 今日のデイリー情報を確認
        reward_res = await asyncio.to_thread(
            lambda: supabase.table("daily_rewards")
            .select("*")
            .eq("user_id", user_id)
            .eq("reward_date", reward_date)
            .limit(1)
            .execute()
        )

        reward_data = (
            reward_res.data[0]
            if reward_res.data
            else None
        )

        # すでに今日のチャット報酬を受け取っていたら終了
        if (
            reward_data
            and reward_data.get("chat_reward") is True
        ):
            return

        # 現在の所持フラワーを取得
        coin_res = await asyncio.to_thread(
            lambda: supabase.table("coins")
            .select("coins")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )

        current_flower = (
            int(coin_res.data[0]["coins"])
            if coin_res.data
            else 0
        )

        new_flower = current_flower + 80

        # フラワーを80付与
        await asyncio.to_thread(
            lambda: supabase.table("coins").upsert({
                "user_id": user_id,
                "coins": new_flower,
                "updated_at": reward_date
            }).execute()
        )

        # 今日のチャット報酬を受取済みにする
        daily_row = {
            "user_id": user_id,
            "reward_date": reward_date,
            "chat_reward": True,
            "vc15_reward": (
                bool(reward_data.get("vc15_reward"))
                if reward_data
                else False
            ),
            "vc60_reward": (
                bool(reward_data.get("vc60_reward"))
                if reward_data
                else False
            ),
            "vc_seconds": (
                int(reward_data.get("vc_seconds") or 0)
                if reward_data
                else 0
            ),
            "vc_join_time": (
                reward_data.get("vc_join_time")
                if reward_data
                else None
            )
        }

        await asyncio.to_thread(
            lambda: supabase.table("daily_rewards")
            .upsert(daily_row)
            .execute()
        )

        embed = discord.Embed(
            title="🌸 出席ありがとう！",
            description=(
                "本日の出席を確認しました。\n\n"
                "🎁 **+80フラワー獲得！**"
            ),
            color=0xFF69B4
        )

        embed.set_footer(
            text=f"現在の所持フラワー：{new_flower:,}🌸"
        )

        try:
            dm = await message.author.create_dm()

            await dm.send(
                embed=embed
            )

        except discord.Forbidden:
            print(
                f"CHAT REWARD DM送信不可: "
                f"{message.author.display_name}",
                flush=True
            )

        print(
            f"CHAT DAILY REWARD: "
            f"{message.author.display_name} +80",
            flush=True
        )
    
    except Exception as e:
        print(
            "CHAT DAILY REWARD ERROR:",
            repr(e),
            flush=True
        )


async def start_daily_vc_tracking(member):
    try:
        reward_date = str(get_today())
        now = datetime.now(JST).isoformat()

        res = (
            supabase.table("daily_rewards")
            .select("*")
            .eq("user_id", member.id)
            .eq("reward_date", reward_date)
            .execute()
        )

        if res.data:
            # 入室時刻が記録済みなら上書きしない
            if res.data[0].get("vc_join_time"):
                return

            (
                supabase.table("daily_rewards")
                .update({
                    "vc_join_time": now
                })
                .eq("user_id", member.id)
                .eq("reward_date", reward_date)
                .execute()
            )

        else:
            supabase.table("daily_rewards").insert({
                "user_id": member.id,
                "reward_date": reward_date,
                "chat_reward": False,
                "vc15_reward": False,
                "vc60_reward": False,
                "vc_seconds": 0,
                "vc_join_time": now
            }).execute()

        print(
            f"VC TRACKING START: {member.display_name}",
            flush=True
        )

    except Exception as e:
        print(
            "VC TRACKING START ERROR:",
            repr(e),
            flush=True
        )

async def finish_daily_vc_tracking(member):
    try:
        reward_date = str(get_today())

        res = (
            supabase.table("daily_rewards")
            .select("*")
            .eq("user_id", member.id)
            .eq("reward_date", reward_date)
            .execute()
        )

        if not res.data:
            return

        data = res.data[0]
        join_time_text = data.get("vc_join_time")

        if not join_time_text:
            return

        join_time = datetime.fromisoformat(join_time_text)
        now = datetime.now(JST)

        session_seconds = max(
            0,
            int((now - join_time).total_seconds())
        )

        total_seconds = (
            data.get("vc_seconds", 0) or 0
        ) + session_seconds

        vc15_reward = data.get("vc15_reward", False)
        vc60_reward = data.get("vc60_reward", False)

        reward = 0
        reward_text = []

        if total_seconds >= 15 * 60 and not vc15_reward:
            reward += 200
            vc15_reward = True
            reward_text.append("VC15分報酬\n+200フラワー")

        if total_seconds >= 60 * 60 and not vc60_reward:
            reward += 500
            vc60_reward = True
            reward_text.append("VC60分報酬\n+500フラワー")

        (
            supabase.table("daily_rewards")
            .update({
                "vc_seconds": total_seconds,
                "vc_join_time": None,
                "vc15_reward": vc15_reward,
                "vc60_reward": vc60_reward
            })
            .eq("user_id", member.id)
            .eq("reward_date", reward_date)
            .execute()
        )

        if reward <= 0:
            print(
                f"VC TRACKING END: {member.display_name} "
                f"{total_seconds}秒",
                flush=True
            )
            return

        coin_res = (
            supabase.table("coins")
            .select("*")
            .eq("user_id", member.id)
            .execute()
        )

        current_flower = (
            coin_res.data[0].get("coins", 0)
            if coin_res.data
            else 0
        )

        new_flower = current_flower + reward

        supabase.table("coins").upsert({
            "user_id": member.id,
            "coins": new_flower,
            "updated_at": str(get_today())
        }).execute()

        embed = discord.Embed(
            title="🌸 VC参加ありがとう！",
            description="\n\n".join(reward_text),
            color=0xFF69B4
        )

        embed.set_footer(
            text=f"現在の所持フラワー：{new_flower:,}🌸"
        )

        try:
            dm = await member.create_dm()

            msg = await dm.send(
                embed=embed
            )

            await asyncio.sleep(10)

            try:
                await msg.delete()
            except (discord.NotFound, discord.HTTPException):
                pass

        except discord.Forbidden:
            print(
                f"VC REWARD DM送信不可: "
                f"{member.display_name}",
                flush=True
            )

        print(
            f"VC DAILY REWARD: "
            f"{member.display_name} +{reward}",
            flush=True
        )

    except Exception as e:
        print(
            "VC TRACKING END ERROR:",
            repr(e),
            flush=True
        )


def update_vc(user_id):
    today = get_today()

    data = (
        supabase.table("vc_count")
        .select("*")
        .eq("user_id", user_id)
        .execute()
    )

    if not data.data:
        supabase.table("vc_count").insert({
            "user_id": user_id,
            "count": 1,
            "last_date": str(today)
        }).execute()

        return 1

    user = data.data[0]
    last_date = date.fromisoformat(user["last_date"])
    count = user["count"]

    if last_date == today:
        return count

    if last_date == today - timedelta(days=1):
        count += 1
    else:
        count = 1

    (
        supabase.table("vc_count")
        .update({
            "count": count,
            "last_date": str(today)
        })
        .eq("user_id", user_id)
        .execute()
    )

    return count

class MemberSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="付与するメンバーを選択",
            min_values=1,
            max_values=1
        )

    async def callback(self, interaction: discord.Interaction):
        member = self.values[0]

        await interaction.response.send_modal(
            AddCoinModal(member)
        )

class RemoveCoinModal(Modal):
    def __init__(self, member):
        super().__init__(title="個人からフラワー没収")

        self.member = member

        self.amount = TextInput(
            label="没収フラワー",
            placeholder="例：1000",
            required=True
        )

        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            amount = int(self.amount.value)

            if amount <= 0:
                await interaction.response.send_message(
                    "没収フラワーは1以上にしてください。",
                    ephemeral=True
                )
                return

            res = supabase.table("coins").select("*").eq(
                "user_id",
                self.member.id
            ).execute()

            current = res.data[0]["coins"] if res.data else 0
            new = max(0, current - amount)

            supabase.table("coins").upsert({
                "user_id": self.member.id,
                "coins": new,
                "updated_at": str(get_today())
            }).execute()

            await interaction.response.send_message(
                f"{self.member.display_name} から **{amount:,}フラワー** 没収しました\n"
                f"現在の所持フラワー：**{new:,}フラワー**",
                ephemeral=True
            )

        except Exception as e:
            print("REMOVE COIN ERROR:", repr(e), flush=True)

class MemberSelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.add_item(MemberSelect())

class RemoveMemberSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="没収するメンバーを選択",
            min_values=1,
            max_values=1
        )

    async def callback(self, interaction: discord.Interaction):
        member = self.values[0]
        await interaction.response.send_modal(
            RemoveCoinModal(member)
        )

class SetCoinModal(Modal):
    def __init__(self, member):
        super().__init__(title="個人の所持フラワー設定")

        self.member = member

        self.amount = TextInput(
            label="設定フラワー",
            placeholder="例：5000",
            required=True
        )

        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            if not interaction.user.guild_permissions.administrator:
                await interaction.response.send_message(
                    "この操作は運営専用です。",
                    ephemeral=True
                )
                return

            try:
                amount = int(self.amount.value)
            except ValueError:
                await interaction.response.send_message(
                    "フラワーは数字で入力してください。",
                    ephemeral=True
                )
                return

            if amount < 0:
                await interaction.response.send_message(
                    "設定フラワーは0以上にしてください。",
                    ephemeral=True
                )
                return

            supabase.table("coins").upsert({
                "user_id": self.member.id,
                "coins": amount,
                "updated_at": str(get_today())
            }).execute()

            await interaction.response.send_message(
                f"{self.member.display_name} の所持フラワーを "
                f"**{amount:,}フラワー** に設定しました",
                ephemeral=True
            )

        except Exception as e:
            print("SET COIN MODAL ERROR:", repr(e), flush=True)

            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "所持フラワー設定中にエラーが発生しました。",
                    ephemeral=True
                )

class AddAllCoinModal(Modal):
    def __init__(self):
        super().__init__(title="全員にフラワー付与")

        self.amount = TextInput(
            label="付与フラワー",
            placeholder="例：1000",
            required=True
        )

        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            if not interaction.user.guild_permissions.administrator:
                await interaction.response.send_message(
                    "この操作は運営専用です。",
                    ephemeral=True
                )
                return

            try:
                amount = int(self.amount.value)
            except ValueError:
                await interaction.response.send_message(
                    "フラワーは数字で入力してください。",
                    ephemeral=True
                )
                return

            if amount <= 0:
                await interaction.response.send_message(
                    "付与フラワーは1以上にしてください。",
                    ephemeral=True
                )
                return

            await interaction.response.send_message(
                f"全員に **{amount:,}フラワー** 付与します。\n"
                "本当に実行しますか？",
                view=AddAllConfirmView(amount),
                ephemeral=True
            )

        except Exception as e:
            print("ADD ALL COIN MODAL ERROR:", repr(e), flush=True)


class AddAllConfirmView(discord.ui.View):
    def __init__(self, amount: int):
        super().__init__(timeout=60)
        self.amount = amount

    @discord.ui.button(
        label="実行",
        style=discord.ButtonStyle.green
    )
    async def confirm(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        try:
            if not interaction.user.guild_permissions.administrator:
                await interaction.response.send_message(
                    "この操作は運営専用です。",
                    ephemeral=True
                )
                return

            await interaction.response.defer(ephemeral=True)

            members = [
                member
                for member in interaction.guild.members
                if not member.bot
            ]

            updated_count = 0

            for member in members:
                res = supabase.table("coins").select("*").eq(
                    "user_id",
                    member.id
                ).execute()

                current_coins = res.data[0]["coins"] if res.data else 0
                new_coins = current_coins + self.amount

                supabase.table("coins").upsert({
                    "user_id": member.id,
                    "coins": new_coins,
                    "updated_at": str(get_today())
                }).execute()

                updated_count += 1

            await interaction.followup.send(
                f"全員に **{self.amount:,}フラワー** 付与しました。\n"
                f"対象人数：**{updated_count}人**",
                ephemeral=True
            )

            self.stop()

        except Exception as e:
            print("ADD ALL COINS ERROR:", repr(e), flush=True)

            await interaction.followup.send(
                "全員へのフラワー付与中にエラーが発生しました。",
                ephemeral=True
            )

    @discord.ui.button(
        label="キャンセル",
        style=discord.ButtonStyle.gray
    )
    async def cancel(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.edit_message(
            content="全員へのフラワー付与をキャンセルしました。",
            view=None
        )

        self.stop()

class RemoveAllCoinModal(Modal):
    def __init__(self):
        super().__init__(title="全員からフラワー没収")

        self.amount = TextInput(
            label="没収フラワー",
            placeholder="例：1000",
            required=True
        )

        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            if not interaction.user.guild_permissions.administrator:
                await interaction.response.send_message(
                    "この操作は運営専用です。",
                    ephemeral=True
                )
                return

            try:
                amount = int(self.amount.value)
            except ValueError:
                await interaction.response.send_message(
                    "フラワーは数字で入力してください。",
                    ephemeral=True
                )
                return

            if amount <= 0:
                await interaction.response.send_message(
                    "没収フラワーは1以上にしてください。",
                    ephemeral=True
                )
                return

            await interaction.response.send_message(
                f"全員から **{amount:,}フラワー** 没収します。\n"
                "所持フラワーは0未満になりません。\n"
                "本当に実行しますか？",
                view=RemoveAllConfirmView(amount),
                ephemeral=True
            )

        except Exception as e:
            print("REMOVE ALL COIN MODAL ERROR:", repr(e), flush=True)

            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "確認画面の表示中にエラーが発生しました。",
                    ephemeral=True
                )


class RemoveAllConfirmView(discord.ui.View):
    def __init__(self, amount: int):
        super().__init__(timeout=60)
        self.amount = amount

    @discord.ui.button(
        label="実行",
        style=discord.ButtonStyle.red
    )
    async def confirm(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "この操作は運営専用です。",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            members = [
                member
                for member in interaction.guild.members
                if not member.bot
            ]

            updated_count = 0

            for member in members:
                res = supabase.table("coins").select("*").eq(
                    "user_id",
                    member.id
                ).execute()

                current_coins = res.data[0]["coins"] if res.data else 0
                new_coins = max(0, current_coins - self.amount)

                supabase.table("coins").upsert({
                    "user_id": member.id,
                    "coins": new_coins,
                    "updated_at": str(get_today())
                }).execute()

                updated_count += 1

            await interaction.followup.send(
                f"全員から **{self.amount:,}フラワー** 没収しました。\n"
                f"対象人数：**{updated_count}人**",
                ephemeral=True
            )

            self.stop()

        except Exception as e:
            print("REMOVE ALL COINS ERROR:", repr(e), flush=True)

            await interaction.followup.send(
                "全員からのフラワー没収中にエラーが発生しました。",
                ephemeral=True
            )

    @discord.ui.button(
        label="キャンセル",
        style=discord.ButtonStyle.gray
    )
    async def cancel(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.edit_message(
            content="全員からのフラワー没収をキャンセルしました。",
            view=None
        )

        self.stop()



class SetMemberSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="フラワーを設定するメンバーを選択",
            min_values=1,
            max_values=1
        )

    async def callback(self, interaction: discord.Interaction):
        member = self.values[0]

        await interaction.response.send_modal(
            SetCoinModal(member)
        )
        
class SetAllCoinModal(Modal):
    def __init__(self):
        super().__init__(title="全員の所持フラワー設定")

        self.amount = TextInput(
            label="設定フラワー",
            placeholder="例：5000",
            required=True
        )

        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            if not interaction.user.guild_permissions.administrator:
                await interaction.response.send_message(
                    "この操作は運営専用です。",
                    ephemeral=True
                )
                return

            try:
                amount = int(self.amount.value)
            except ValueError:
                await interaction.response.send_message(
                    "フラワーは数字で入力してください。",
                    ephemeral=True
                )
                return

            if amount < 0:
                await interaction.response.send_message(
                    "0以上を入力してください。",
                    ephemeral=True
                )
                return

            await interaction.response.send_message(
                f"全員の所持フラワーを **{amount:,}フラワー** に設定します。\n"
                "本当に実行しますか？",
                view=SetAllConfirmView(amount),
                ephemeral=True
            )

        except Exception as e:
            print("SET ALL MODAL ERROR:", repr(e), flush=True)

class SetAllConfirmView(discord.ui.View):
    def __init__(self, amount):
        super().__init__(timeout=60)
        self.amount = amount

    @discord.ui.button(
        label="実行",
        style=discord.ButtonStyle.blurple
    )
    async def confirm(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.defer(ephemeral=True)

        members = [
            m for m in interaction.guild.members
            if not m.bot
        ]

        for member in members:
            supabase.table("coins").upsert({
                "user_id": member.id,
                "coins": self.amount,
                "updated_at": str(get_today())
            }).execute()

        await interaction.followup.send(
            f"全員の所持フラワーを **{self.amount:,}フラワー** に設定しました。",
            ephemeral=True
        )

    @discord.ui.button(
        label="キャンセル",
        style=discord.ButtonStyle.gray
    )
    async def cancel(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.edit_message(
            content="キャンセルしました。",
            view=None
        )

class SetMemberSelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.add_item(SetMemberSelect())

class RemoveMemberSelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)
        self.add_item(RemoveMemberSelect())

class AddCoinModal(Modal):
    def __init__(self, member):
        super().__init__(title="個人にフラワー付与")

        self.member = member

        self.amount = TextInput(
            label="付与フラワー",
            placeholder="例：1000",
            required=True
        )

        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            if not interaction.user.guild_permissions.administrator:
                await interaction.response.send_message(
                    "この操作は運営専用です。",
                    ephemeral=True
                )
                return

            try:
                amount = int(self.amount.value)
            except ValueError:
                await interaction.response.send_message(
                    "フラワーは数字で入力してください。",
                    ephemeral=True
                )
                return

            if amount <= 0:
                await interaction.response.send_message(
                    "付与フラワーは1以上にしてください。",
                    ephemeral=True
                )
                return

            res = supabase.table("coins").select("*").eq(
                "user_id",
                self.member.id
            ).execute()

            current_coins = res.data[0]["coins"] if res.data else 0
            new_coins = current_coins + amount

            supabase.table("coins").upsert({
                "user_id": self.member.id,
                "coins": new_coins,
                "updated_at": str(get_today())
            }).execute()

            await interaction.response.send_message(
                f"{self.member.display_name} に "
                f"**{amount:,}フラワー** 付与しました\n"
                f"現在の所持フラワー：**{new_coins:,}フラワー**",
                ephemeral=True
            )

        except Exception as e:
            print("ADD COIN MODAL ERROR:", repr(e), flush=True)

            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "フラワー付与中にエラーが発生しました。",
                    ephemeral=True
                )


class CoinManageView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=300)

    async def interaction_check(
        self,
        interaction: discord.Interaction
    ) -> bool:
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "このパネルは運営専用です。",
                ephemeral=True
            )
            return False

        return True

    async def preparing(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            "この機能は現在準備中です。",
            ephemeral=True
        )

    @discord.ui.button(
        label="個人に付与",
        style=discord.ButtonStyle.green,
        row=0
    )
    async def add_personal(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.send_message(
            "付与するメンバーを選択してください。",
            view=MemberSelectView(),
            ephemeral=True
        )

    @discord.ui.button(
        label="個人から没収",
        style=discord.ButtonStyle.red,
        row=0
    )
    async def remove_personal(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.send_message(
            "没収するメンバーを選択してください。",
            view=RemoveMemberSelectView(),
            ephemeral=True
        )

    @discord.ui.button(
        label="個人のフラワー設定",
        style=discord.ButtonStyle.blurple,
        row=0
    )
    async def set_personal(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.send_message(
            "フラワーを設定するメンバーを選択してください。",
            view=SetMemberSelectView(),
            ephemeral=True
        )

    @discord.ui.button(
        label="全員に付与",
        style=discord.ButtonStyle.green,
        row=1
    )
    async def add_all(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.send_modal(
            AddAllCoinModal()
        )

    @discord.ui.button(
        label="全員から没収",
        style=discord.ButtonStyle.red,
        row=1
    )
    async def remove_all(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.send_modal(
            RemoveAllCoinModal()
        )

    @discord.ui.button(
        label="全員のフラワー設定",
        style=discord.ButtonStyle.blurple,
        row=1
    )
    async def set_all(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.send_modal(
            SetAllCoinModal()
        )

    @discord.ui.button(
        label="閉じる",
        style=discord.ButtonStyle.gray,
        row=2
    )
    async def close_panel(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        await interaction.response.edit_message(
            content="フラワー管理パネルを閉じました。",
            embed=None,
            view=None
        )
        
@bot.tree.command(
    name="出席簿",
    description="ユーザーの連続出席日数を見る",
    guild=discord.Object(id=GUILD_ID)
)
async def vccount(interaction: discord.Interaction, member: discord.Member = None):

    if member is None:
        member = interaction.user

    try:
        res = supabase.table("vc_count").select("*").eq("user_id", member.id).execute()
        count = res.data[0]["count"] if res.data else 0

        await interaction.response.send_message(
            f"{member.display_name} の連続出席日数は **{count}日** です"
        )

    except Exception as e:
        print("ERROR:", repr(e), flush=True)

async def get_attendance_name(guild, row):
    user_id = int(row["user_id"])
    member = guild.get_member(user_id) if guild else None
    user = member

    if user is None and guild:
        try:
            member = await guild.fetch_member(user_id)
            user = member
        except discord.HTTPException:
            pass

    if user is None:
        try:
            user = await bot.fetch_user(user_id)
        except discord.HTTPException:
            pass

    if user is not None:
        username = user.name
        display_name = user.display_name

        if member is None:
            display_name = row.get("display_name") or display_name

        if (
            row.get("username") != username
            or row.get("display_name") != display_name
        ):
            try:
                await asyncio.to_thread(
                    lambda: supabase.table("vc_count")
                    .update({
                        "username": username,
                        "display_name": display_name
                    })
                    .eq("user_id", row["user_id"])
                    .execute()
                )
            except Exception as e:
                print("NAME SAVE ERROR:", repr(e), flush=True)

        return display_name

    return (
        row.get("display_name")
        or row.get("username")
        or f"名前未取得 ({user_id})"
    )

@bot.tree.command(
    name="出席名前同期",
    description="出席記録のユーザー名を一括更新します",
    guild=discord.Object(id=GUILD_ID)
)
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def sync_attendance_names(
    interaction: discord.Interaction
):
    await interaction.response.defer(ephemeral=True)

    success = 0
    failed = 0
    start = 0

    try:
        while True:
            res = await asyncio.to_thread(
                lambda: supabase.table("vc_count")
                .select("user_id,username,display_name")
                .order("user_id")
                .range(start, start + 99)
                .execute()
            )

            if not res.data:
                break

            for row in res.data:
                try:
                    user_id = int(row["user_id"])
                    member = interaction.guild.get_member(user_id)

                    if member is None:
                        try:
                            member = await interaction.guild.fetch_member(
                                user_id
                            )
                        except discord.NotFound:
                            pass

                    user = member

                    if user is None:
                        user = await bot.fetch_user(user_id)

                    display_name = (
                        member.display_name if member
                        else row.get("display_name") or user.display_name
                    )

                    await asyncio.to_thread(
                        lambda: supabase.table("vc_count")
                        .update({
                            "username": user.name,
                            "display_name": display_name
                        })
                        .eq("user_id", row["user_id"])
                        .execute()
                    )

                    success += 1

                except Exception as e:
                    failed += 1
                    print("NAME SYNC ERROR:", repr(e), flush=True)

                await asyncio.sleep(0.5)

            start += len(res.data)

        await interaction.followup.send(
            f"🌸 ユーザー名同期完了！\n"
            f"成功：{success}人\n"
            f"失敗：{failed}人",
            ephemeral=True
        )

    except Exception as e:
        print("SYNC ERROR:", repr(e), flush=True)

        await interaction.followup.send(
            f"同期中にエラーが発生しました。\n"
            f"成功：{success}人\n"
            f"失敗：{failed}人",
            ephemeral=True
        )

async def create_ranking_text(guild, page: int, mode="count"):
    page = max(1, page)
    start = (page - 1) * 10
    end = start + 9

    column = "max_count" if mode == "max_count" else "count"

    res = await asyncio.to_thread(
        lambda: supabase.table("vc_count")
        .select("*")
        .order(column, desc=True)
        .order("user_id")
        .range(start, end)
        .execute()
    )

    if not res.data:
        return "データがありません"

    if column == "max_count":
        title = "👑 歴代最高出席ランキング"
    else:
        title = "🏆 連続出席日数ランキング"

    text = (
        f"{title}\n"
        f"（{start + 1}位 ～ {start + len(res.data)}位）\n\n"
    )

    for i, row in enumerate(res.data, start=start + 1):
        name = await get_attendance_name(guild, row)
        name = discord.utils.escape_markdown(name)
        name = discord.utils.escape_mentions(name)

        medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, "▫️")

        text += (
            f"{medal} {i}位：{name}"
            f" - {row.get(column, 0)}日\n"
        )

    return text


class RankingView(discord.ui.View):
    def __init__(self, page: int, mode="count"):
        super().__init__(timeout=None)
        self.page = page
        self.mode = mode

    async def update_ranking(self, interaction, page, mode):
        await interaction.response.defer()

        try:
            text = await create_ranking_text(
                interaction.guild,
                page,
                mode
            )

            if text == "データがありません":
                await interaction.followup.send(
                    "これ以上ページはありません",
                    ephemeral=True
                )
                return

            self.page = page
            self.mode = mode

            await interaction.edit_original_response(
                content=text,
                view=self,
                allowed_mentions=discord.AllowedMentions.none()
            )

        except Exception as e:
            print("RANKING ERROR:", repr(e), flush=True)
            await interaction.followup.send(
                "ランキングの取得に失敗しました",
                ephemeral=True
            )

    @discord.ui.button(
        label="前へ",
        style=discord.ButtonStyle.gray
    )
    async def prev_page(self, interaction: discord.Interaction, button: Button):
        if self.page <= 1:
            await interaction.response.send_message(
                "これ以上前のページはありません",
                ephemeral=True
            )
            return

        await self.update_ranking(
            interaction, self.page - 1, self.mode
        )

    @discord.ui.button(
        label="次へ",
        style=discord.ButtonStyle.gray
    )
    async def next_page(self, interaction: discord.Interaction, button: Button):
        await self.update_ranking(
            interaction, self.page + 1, self.mode
        )

    @discord.ui.button(
        label="現在のランキング",
        style=discord.ButtonStyle.blurple
    )
    async def current_ranking(self, interaction: discord.Interaction, button: Button):
        await self.update_ranking(
            interaction, 1, "count"
        )

    @discord.ui.button(
        label="歴代最高ランキング",
        style=discord.ButtonStyle.green
    )
    async def best_ranking(self, interaction: discord.Interaction, button: Button):
        await self.update_ranking(
            interaction, 1, "max_count"
        )

async def create_flower_ranking_text(guild, page: int):
    if page < 1:
        page = 1

    start = (page - 1) * 10
    end = start + 9

    res = supabase.table("coins").select("*").order(
        "coins",
        desc=True
    ).range(start, end).execute()

    if not res.data:
        return "データがありません"

    text = (
        f"フラワーランキング\n"
        f"（{start + 1}位 ～ {start + len(res.data)}位）\n\n"
    )

    for i, row in enumerate(res.data, start=start + 1):
        user_id = int(row["user_id"])
        member = guild.get_member(user_id)

        if member:
            name = member.display_name
        else:
            name = f"ID:{user_id}"

        text += f"{i}位：{name} - {row['coins']:,}フラワー\n"

    return text

class FlowerRankingView(discord.ui.View):
    def __init__(self, page: int):
        super().__init__(timeout=None)
        self.page = page

    @discord.ui.button(label="前へ", style=discord.ButtonStyle.gray)
    async def prev_page(self, interaction: discord.Interaction, button: Button):
        if self.page <= 1:
            await interaction.response.send_message(
                "これ以上前のページはありません",
                ephemeral=True
            )
            return

        self.page -= 1

        text = await create_flower_ranking_text(
            interaction.guild,
            self.page
        )

        await interaction.response.edit_message(
            content=text,
            view=self
        )

    @discord.ui.button(label="次へ", style=discord.ButtonStyle.gray)
    async def next_page(self, interaction: discord.Interaction, button: Button):
        self.page += 1

        text = await create_flower_ranking_text(
            interaction.guild,
            self.page
        )

        if text == "データがありません":
            self.page -= 1

            await interaction.response.send_message(
                "これ以上次のページはありません",
                ephemeral=True
            )
            return

        await interaction.response.edit_message(
            content=text,
            view=self
        )
        
@bot.tree.command(name="出席ランキング", description="連続出席日数ランキングをページごとに見る", guild=discord.Object(id=GUILD_ID))
async def ranking(
    interaction: discord.Interaction,
    page: int = 1
):
    try:
        text = await create_ranking_text(interaction.guild, page)

        if text == "データがありません":
            await interaction.response.send_message("データがありません")
            return

        await interaction.response.send_message(
            text[:1900],
            view=RankingView(page),
            allowed_mentions=discord.AllowedMentions.none()
        )

    except Exception as e:
        print("RANKING ERROR:", repr(e), flush=True)

@bot.tree.command(
    name="フラワーランキング",
    description="所持フラワーランキングをページごとに見る",
    guild=discord.Object(id=GUILD_ID)
)
async def flower_ranking(
    interaction: discord.Interaction,
    page: int = 1
):
    try:
        text = await create_flower_ranking_text(
            interaction.guild,
            page
        )

        if text == "データがありません":
            await interaction.response.send_message(
                "データがありません"
            )
            return

        await interaction.response.send_message(
            text[:1900],
            view=FlowerRankingView(page),
            allowed_mentions=discord.AllowedMentions.none()
        )

    except Exception as e:
        print("FLOWER RANKING ERROR:", repr(e), flush=True)

@bot.tree.command(
    name="花贈り",
    description="指定したメンバーへフラワーを贈る",
    guild=discord.Object(id=GUILD_ID)
)
async def flower_transfer(
    interaction: discord.Interaction,
    member: discord.Member,
    amount: int,
    reason: str = None
):
    await interaction.response.defer(ephemeral=True)

    try:
        if member.bot:
            await interaction.followup.send(
                "Botには花贈りできません。",
                ephemeral=True
            )
            return

        if member.id == interaction.user.id:
            await interaction.followup.send(
                "自分自身には花贈りできません。",
                ephemeral=True
            )
            return

        if amount <= 0:
            await interaction.followup.send(
                "贈るフラワーは1以上にしてください。",
                ephemeral=True
            )
            return

        sender_res = supabase.table("coins").select("*").eq(
            "user_id",
            interaction.user.id
        ).execute()

        sender_coins = sender_res.data[0]["coins"] if sender_res.data else 0

        if sender_coins < amount:
            await interaction.followup.send(
                f"フラワーが足りません。\n"
                f"現在の所持フラワー：**{sender_coins:,}フラワー**",
                ephemeral=True
            )
            return

        receiver_res = supabase.table("coins").select("*").eq(
            "user_id",
            member.id
        ).execute()

        receiver_coins = receiver_res.data[0]["coins"] if receiver_res.data else 0

        new_sender_coins = sender_coins - amount
        new_receiver_coins = receiver_coins + amount

        supabase.table("coins").upsert({
            "user_id": interaction.user.id,
            "coins": new_sender_coins,
            "updated_at": str(get_today())
        }).execute()

        supabase.table("coins").upsert({
            "user_id": member.id,
            "coins": new_receiver_coins,
            "updated_at": str(get_today())
        }).execute()

        reason_text = (
            reason.strip()
            if reason and reason.strip()
            else "理由なし"
        )

        await interaction.followup.send(
            f"{member.display_name} に **{amount:,}フラワー** 贈りました。\n"
            f"理由：**{reason_text}**\n"
            f"現在の所持フラワー：**{new_sender_coins:,}フラワー**",
            ephemeral=True
        )

        log_channel = interaction.guild.get_channel(
            FLOWER_LOG_CHANNEL_ID
        )

        if log_channel:
            embed = discord.Embed(
                title="花贈りログ",
                color=0x2F3136
            )

            embed.set_author(
                name=f"贈り主：{interaction.user.display_name}",
                icon_url=interaction.user.display_avatar.url
            )

            embed.set_thumbnail(
                url=member.display_avatar.url
            )

            embed.add_field(
                name="贈り主",
                value=(
                    f"{interaction.user.display_name}\n"
                    f"ID：{interaction.user.id}"
                ),
                inline=False
            )

            embed.add_field(
                name="受取人",
                value=(
                    f"{member.display_name}\n"
                    f"ID：{member.id}"
                ),
                inline=False
            )

            embed.add_field(
                name="贈ったフラワー",
                value=f"{amount:,} フラワー",
                inline=False
            )

            embed.add_field(
                name="理由",
                value=reason_text,
                inline=False
            )

            embed.add_field(
                name="贈与後残高",
                value=(
                    f"贈り主：{new_sender_coins:,} フラワー\n"
                    f"受取人：{new_receiver_coins:,} フラワー"
                ),
                inline=False
            )

            embed.add_field(
                name="日時",
                value=datetime.now(
                    pytz.timezone("Asia/Tokyo")
                ).strftime("%Y/%m/%d %H:%M:%S"),
                inline=False
            )

            await log_channel.send(embed=embed)
            
    except Exception as e:
        print("FLOWER TRANSFER ERROR:", repr(e), flush=True)

        await interaction.followup.send(
            "花贈り中にエラーが発生しました。",
            ephemeral=True
        )

@app_commands.default_permissions(administrator=True)
@bot.tree.command(
    name="スロット設定パネル",
    description="本日のスロット設定配分を変更する",
    guild=discord.Object(id=GUILD_ID)
)
async def slot_setting_panel(
    interaction: discord.Interaction
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "このコマンドは運営専用です。",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title="スロット設定管理",
        description=(
            "本日の営業タイプを選んでください。\n\n"
            "選択すると、今日の100台設定が"
            "その配分で再抽選されます。"
        ),
        color=0x2F3136
    )

    await interaction.response.send_message(
        embed=embed,
        view=SlotSettingAdminView(),
        ephemeral=True
    )
        
@bot.tree.command(
    name="自分の順位",
    description="自分の連続出席順位を見る",
    guild=discord.Object(id=GUILD_ID)
)
async def myrank(interaction: discord.Interaction):
    try:
        res = supabase.table("vc_count").select("*").order(
            "count",
            desc=True
        ).execute()

        if not res.data:
            await interaction.response.send_message("データがありません")
            return

        for i, row in enumerate(res.data, start=1):
            if int(row["user_id"]) == interaction.user.id:
                await interaction.response.send_message(
                    f"🏆 あなたの順位\n\n"
                    f"順位：{i}位\n"
                    f"連続出席：{row['count']}日"
                )
                return

        await interaction.response.send_message(
            "まだ出席記録がありません"
        )

    except Exception as e:
        print("MYRANK ERROR:", repr(e), flush=True)

@bot.tree.command(
    name="順位",
    description="指定した人の連続出席順位を見る",
    guild=discord.Object(id=GUILD_ID)
)
async def member_rank(interaction: discord.Interaction, member: discord.Member):
    try:
        res = supabase.table("vc_count").select("*").order(
            "count",
            desc=True
        ).execute()

        if not res.data:
            await interaction.response.send_message("データがありません")
            return

        for i, row in enumerate(res.data, start=1):
            if int(row["user_id"]) == member.id:
                await interaction.response.send_message(
                    f"🏆 順位\n\n"
                    f"対象：{member.display_name}\n"
                    f"順位：{i}位\n"
                    f"連続出席：{row['count']}日"
                )
                return

        await interaction.response.send_message(
            f"{member.display_name} の出席記録がありません"
        )

    except Exception as e:
        print("MEMBER RANK ERROR:", repr(e), flush=True)

@bot.tree.command(
    name="プロフィール",
    description="プロフィールを見る",
    guild=discord.Object(id=GUILD_ID)
)

async def profile_view(interaction: discord.Interaction, member: discord.Member = None):

    if member is None:
        member = interaction.user

    res = supabase.table("profiles").select("*").eq("user_id", member.id).execute()
    vc_res = supabase.table("vc_count").select("*").eq("user_id", member.id).execute()

    if not res.data:
        await interaction.response.send_message(
            f"{member.display_name} はまだプロフィール未設定です"
        )
        return

    profile = res.data[0]
    count = vc_res.data[0]["count"] if vc_res.data else 0

    theme_name = profile.get("theme_color") or "purple"
    theme_color = THEME_COLORS.get(theme_name, 0x8b5cf6)

    embed = discord.Embed(
        title=f"🪪 {member.display_name} のプロフィール",
        color=theme_color
    )

    embed.description = (
        f"**👤 名前**\n"
        f"{profile.get('name') or '未設定'}\n\n"

        f"**💬 性格と接し方**\n"
        f"{profile.get('personality') or '未設定'}\n\n"

        f"**⚠️ 苦手・絡む時の注意**\n"
        f"{profile.get('caution') or '未設定'}\n\n"

        f"**🎮 やってるゲーム**\n"
        f"{profile.get('games') or '未設定'}\n\n"

        f"**📝 一言**\n"
        f"{profile.get('message') or '未設定'}\n\n"

        f"**🔥 連続出席日数**\n"
        f"{count}日"
    )

    embed.set_thumbnail(url=member.display_avatar.url)

    embed.set_footer(
        text=f"User ID: {member.id}"
    )

    await interaction.response.send_message(embed=embed)

@bot.tree.command(
    name="所持金",
    description="自分の所持コインを確認する",
    guild=discord.Object(id=GUILD_ID)
)
async def balance(interaction: discord.Interaction):
    try:
        res = supabase.table("coins").select("*").eq(
            "user_id",
            interaction.user.id
        ).execute()

        coins = res.data[0]["coins"] if res.data else 0

        await interaction.response.send_message(
            f"所持金：**{coins:,}コイン**"
        )

    except Exception as e:
        print("BALANCE ERROR:", repr(e), flush=True)

@bot.tree.command(
    name="コイン管理",
    description="運営用のコイン管理パネルを開く",
    guild=discord.Object(id=GUILD_ID)
)
@app_commands.default_permissions(administrator=True)
async def coin_manage(interaction: discord.Interaction):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "このコマンドは運営専用です。",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title="コイン管理",
        description=(
            "**個人操作**\n"
            "個人への付与・没収・金額設定\n\n"
            "**全体操作**\n"
            "全員への付与・没収・金額設定\n\n"
            "下のボタンから操作を選択してください。"
        ),
        color=0xf5b642
    )

    await interaction.response.send_message(
        embed=embed,
        view=CoinManageView(),
        ephemeral=True
    )

@bot.tree.command(
    name="プロフィールパネル",
    description="プロフィール作成パネルを表示する",
    guild=discord.Object(id=GUILD_ID)
)
async def profile_panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="自己紹介作成",
        description="下のボタンを押して自己紹介を作成・修正してください。",
        color=0x8b5cf6
    )

    await interaction.response.send_message(embed=embed, view=ProfileView())

@bot.event
async def on_ready():
    print("Bot ready", flush=True)
    print("SUPABASE_URL:", repr(SUPABASE_URL), flush=True)

    guild = discord.Object(id=GUILD_ID)
    synced = await bot.tree.sync(guild=guild)

    print(f"{bot.user} でログインしました", flush=True)
    print(f"同期したコマンド数: {len(synced)}", flush=True)
    for cmd in synced:
        print(cmd.name, flush=True)

    if not daily_slot_setting_update.is_running():
        daily_slot_setting_update.start()

    try:
        created = await asyncio.to_thread(
            generate_slot_settings
        )

        if created:
            print(
                "不足していた本日の通常営業設定を生成しました",
                flush=True
            )

    except Exception as e:
        print(
            "STARTUP SLOT SETTING ERROR:",
            repr(e),
            flush=True
        )
    
@bot.event
async def on_voice_state_update(member, before, after):
    if member.bot:
        return

    if after.channel is not None and before.channel != after.channel:
        count = update_vc(member.id)

        await start_daily_vc_tracking(member)

        print(
            f"{member.display_name} の連続出席日数: {count}",
            flush=True
        )

        res = (
            supabase.table("profiles")
            .select("*")
            .eq("user_id", member.id)
            .execute()
        )

        if res.data:
            profile = res.data[0]

            theme_name = profile.get("theme_color") or "purple"
            theme_color = THEME_COLORS.get(
                theme_name,
                0x8b5cf6
            )

            embed = discord.Embed(
                title=f"🎧 {member.display_name} さんがVCに参加しました",
                color=theme_color
            )

            embed.description = (
                f"**👤 名前**\n"
                f"{profile.get('name') or '未設定'}\n\n"

                f"**💬 性格と接し方**\n"
                f"{profile.get('personality') or '未設定'}\n\n"

                f"**⚠️ 苦手・絡む時の注意**\n"
                f"{profile.get('caution') or '未設定'}\n\n"

                f"**🎮 やってるゲーム**\n"
                f"{profile.get('games') or '未設定'}\n\n"

                f"**📝 一言**\n"
                f"{profile.get('message') or '未設定'}\n\n"

                f"**🔥 連続出席日数**\n"
                f"{count}日"
            )

        embed.set_thumbnail(
            url=member.display_avatar.url
        )

        channel = after.channel

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            print(
                f"VC参加通知を送信できません: {channel.name}",
                flush=True
            )
            
    # VCから完全に抜けた時
    if before.channel is not None and after.channel is None:
        await finish_daily_vc_tracking(member)

@bot.event
async def on_message(message):
    if message.author.bot or message.guild is None:
        return

    update_vc(message.author.id)

    await give_daily_chat_reward(message)

    if message.channel.id in [MALE_INTRO_CHANNEL_ID, FEMALE_INTRO_CHANNEL_ID]:

        try:
            async for msg in message.channel.history(limit=30):
                if msg.author == bot.user and msg.content.strip() == INTRO_TEMPLATE.strip():
                    await msg.delete()
        except Exception as e:
            print("TEMPLATE DELETE ERROR:", repr(e), flush=True)

        try:
            await message.channel.send(INTRO_TEMPLATE)
        except Exception as e:
            print("TEMPLATE SEND ERROR:", repr(e), flush=True)

    await bot.process_commands(message)

@bot.event
async def on_member_remove(member):
    channel = bot.get_channel(LOG_CHANNEL_ID)

    if channel is None:
        return

    join_date = member.joined_at

    if join_date:
        days = (discord.utils.utcnow() - join_date).days
        join_text = join_date.strftime("%Y/%m/%d")
    else:
        days = 0
        join_text = "不明"

    roles = [
        role.name
        for role in member.roles
        if role.name != "@everyone"
    ]

    role_text = " / ".join(roles) if roles else "なし"

    embed = discord.Embed(
        title="【生徒退出】",
        color=discord.Color.red()
    )

    embed.description = (
        f"{member.display_name}\n"
        f"ID：{member.id}\n\n"

        f"参加日\n"
        f"{join_text}\n\n"

        f"在籍日数\n"
        f"{days}日\n\n"

        f"ロール\n"
        f"{role_text}\n\n"

        f"退出日時\n"
        f"{datetime.now(pytz.timezone('Asia/Tokyo')).strftime('%Y/%m/%d %H:%M')}"
)
    
    embed.set_thumbnail(url=member.display_avatar.url)

    try:
        await channel.send(embed=embed)
    except discord.HTTPException as e:
        print("MEMBER REMOVE LOG SEND ERROR:", repr(e), flush=True)
        
@bot.tree.command(
    name="出席修正",
    description="現在の連続出席日数を修正します",
    guild=discord.Object(id=GUILD_ID)
)
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    member="修正するメンバー",
    count="修正後の出席日数",
    reason="修正する理由"
)
async def admin_attendance_edit(
    interaction: discord.Interaction,
    member: discord.Member,
    count: int,
    reason: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "管理者のみ使用できます。",
            ephemeral=True
        )
        return

    if count < 0 or not reason.strip():
        await interaction.response.send_message(
            "日数と修正理由を正しく入力してください。",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)

    try:
        res = await asyncio.to_thread(
            lambda: supabase_admin.rpc(
                "admin_edit_attendance",
                {
                    "p_admin_id": str(interaction.user.id),
                    "p_user_id": str(member.id),
                    "p_count": count,
                    "p_reason": reason
                }
            ).execute()
        )

        data = res.data
        
        await interaction.followup.send(
            f"🌸 出席日数の修正完了！\n\n"
            f"対象：{member.display_name}\n"
            f"変更前：{data['old_count']}日\n"
            f"変更後：{data['new_count']}日\n"
            f"歴代最高：{data['max_count']}日\n"
            f"理由：{reason}\n\n"
            f"バックアップ・修正履歴保存完了",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )

    except Exception as e:
        print("ATTENDANCE EDIT ERROR:", repr(e), flush=True)
        await interaction.followup.send(
            "出席日数の修正に失敗しました。ログを確認してください。",
            ephemeral=True
        )


@bot.tree.command(
    name="最高出席修正",
    description="歴代最高出席日数を修正します",
    guild=discord.Object(id=GUILD_ID)
)
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    member="修正するメンバー",
    count="修正後の最高出席日数",
    reason="修正する理由"
)
async def admin_attendance_max_edit(
    interaction: discord.Interaction,
    member: discord.Member,
    count: int,
    reason: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "管理者のみ使用できます。",
            ephemeral=True
        )
        return

    if count < 0 or not reason.strip():
        await interaction.response.send_message(
            "日数と修正理由を正しく入力してください。",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)

    try:
        res = await asyncio.to_thread(
            lambda: supabase_admin.rpc(
                "admin_edit_attendance_max",
                {
                    "p_admin_id": str(interaction.user.id),
                    "p_user_id": str(member.id),
                    "p_max_count": count,
                    "p_reason": reason
                }
            ).execute()
        )

        data = res.data
        
        await interaction.followup.send(
            f"👑 歴代最高記録の修正完了！\n\n"
            f"対象：{member.display_name}\n"
            f"現在の出席：{data['count']}日\n"
            f"変更前：{data['old_max_count']}日\n"
            f"変更後：{data['new_max_count']}日\n"
            f"理由：{reason}\n\n"
            f"バックアップ・修正履歴保存完了",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none()
        )

    except Exception as e:
        print("MAX ATTENDANCE EDIT ERROR:", repr(e), flush=True)
        await interaction.followup.send(
            "最高記録の修正に失敗しました。\n"
            "現在の出席日数より低い記録は設定できません。",
            ephemeral=True
        )

keep_alive()
bot.run(TOKEN)
