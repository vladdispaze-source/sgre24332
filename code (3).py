
import asyncio
import logging
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
import psycopg2 # Импортируем библиотеку для работы с PostgreSQL
from psycopg2 import OperationalError, errors # Импортируем типы ошибок PostgreSQL

# --- НАСТРОЙКИ ---
TOKEN = '8745417796:AAGnT5dYPv1hGdrrBSxdF40vn7dtXgU_Il4'  # Ваш токен бота
ADMIN_ID = 8783731724       # Ваш ID администратора

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
bot = Bot(token=TOKEN, parse_mode="HTML") # Добавил parse_mode для удобства
dp = Dispatcher()

# --- БАЗА ДАННЫХ (PostgreSQL) ---
DATABASE_URL = "postgresql://bothost_db_08b518f56a99:8BFmoyPgH-gHaXBJ7O7Wzvdhy0jjukv2BFBEsEOXWRU@node1.pghost.ru:32859/bothost_db_08b518f56a99"

def connect_db():
    """Устанавливает соединение с базой данных PostgreSQL."""
    try:
        conn = psycopg2.connect(DATABASE_URL)
        return conn
    except OperationalError as e:
        logging.error(f"Не удалось подключиться к PostgreSQL: {e}")
        return None

def init_db():
    """Инициализирует базу данных PostgreSQL."""
    conn = connect_db()
    if not conn:
        logging.error("Не удалось подключиться к БД для инициализации.")
        return

    cur = conn.cursor()
    try:
        # Таблица заказов
        cur.execute('''
            CREATE TABLE IF NOT EXISTS orders 
            (
                id SERIAL PRIMARY KEY, 
                name TEXT NOT NULL, 
                max_people INTEGER NOT NULL, 
                current_people INTEGER DEFAULT 0
            )
        ''')
        # Таблица записей пользователей на заказы
        cur.execute('''
            CREATE TABLE IF NOT EXISTS user_orders 
            (
                user_id BIGINT NOT NULL, 
                order_id INTEGER NOT NULL, 
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
                PRIMARY KEY (user_id, order_id)
            )
        ''')
        # Таблица для хранения ID всех пользователей, которые писали боту
        cur.execute('''
            CREATE TABLE IF NOT EXISTS users
            (
                user_id BIGINT PRIMARY KEY
            )
        ''')
        conn.commit()
        logging.info("База данных PostgreSQL успешно проинициализирована.")
    except Exception as e:
        logging.error(f"Ошибка при инициализации БД PostgreSQL: {e}")
        conn.rollback()
    finally:
        cur.close()
        conn.close()

# --- СОСТОЯНИЯ (FSM) ---
class OrderForm(StatesGroup):
    waiting_for_name = State()
    waiting_for_count = State()

# --- КЛАВИАТУРЫ ---
def get_admin_kb():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="➕ Создать заказ")],
        [KeyboardButton(text="📜 Список заказов")]
    ], resize_keyboard=True)

def get_user_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📜 Список заказов")]], resize_keyboard=True)

# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---
def get_order_from_db(order_id: int):
    """Получает данные заказа из PostgreSQL."""
    conn = connect_db()
    if not conn:
        return None

    cur = conn.cursor()
    try:
        cur.execute("SELECT id, name, max_people, current_people FROM orders WHERE id = %s", (order_id,))
        order = cur.fetchone()
        return order
    except Exception as e:
        logging.error(f"Ошибка при получении заказа {order_id} из БД: {e}")
        return None
    finally:
        cur.close()
        conn.close()

def add_user_to_db(user_id: int):
    """Добавляет пользователя в базу PostgreSQL, если его там еще нет."""
    conn = connect_db()
    if not conn:
        return

    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO users (user_id) VALUES (%s)", (user_id,))
        conn.commit()
    except errors.UniqueViolation: # Пользователь уже существует
        conn.rollback() # Откатываем транзакцию, так как INSERT не прошел
        pass
    except Exception as e:
        logging.error(f"Ошибка при добавлении пользователя {user_id} в БД: {e}")
        conn.rollback()
    finally:
        cur.close()
        conn.close()

def get_all_user_ids():
    """Получает список ID всех зарегистрированных пользователей из PostgreSQL."""
    conn = connect_db()
    if not conn:
        return []

    cur = conn.cursor()
    try:
        cur.execute("SELECT user_id FROM users")
        user_ids = [row[0] for row in cur.fetchall()]
        return user_ids
    except Exception as e:
        logging.error(f"Ошибка при получении списка пользователей из БД: {e}")
        return []
    finally:
        cur.close()
        conn.close()

async def notify_all_users(message_text: str, reply_markup: InlineKeyboardMarkup = None):
    """Отправляет сообщение всем зарегистрированным пользователям."""
    user_ids = get_all_user_ids()
    for user_id in user_ids:
        try:
            # Отправляем сообщение, кроме админа, если он сам создал заказ
            # (админу будет отправлено через команду/кнопку)
            if user_id != ADMIN_ID:
                await bot.send_message(user_id, message_text, reply_markup=reply_markup)
        except Exception as e:
            logging.error(f"Не удалось отправить сообщение пользователю {user_id}: {e}")

# --- ХЕНДЛЕРЫ ---

@dp.message(Command("start"))
async def start(message: types.Message):
    user_id = message.from_user.id
    add_user_to_db(user_id) # Добавляем пользователя в базу

    if user_id == ADMIN_ID:
        await message.answer("Привет, админ! Выбирай действие на кнопках ниже:", reply_markup=get_admin_kb())
    else:
        await message.answer("Привет! Нажми кнопку Список заказов, чтобы увидеть доступные записи.", reply_markup=get_user_kb())

# 1. СОЗДАНИЕ ЗАКАЗА (АДМИН)
@dp.message(F.text == "➕ Создать заказ", F.from_user.id == ADMIN_ID)
async def cmd_create_order(message: types.Message, state: FSMContext):
    await state.set_state(OrderForm.waiting_for_name)
    await message.answer("Введите название заказа:")

@dp.message(OrderForm.waiting_for_name)
async def process_name(message: types.Message, state: FSMContext):
    await state.update_data(name=message.text)
    await state.set_state(OrderForm.waiting_for_count)
    await message.answer(f"Сколько человек нужно для заказа '{message.text}'?")

@dp.message(OrderForm.waiting_for_count)
async def process_count(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        return await message.answer("Пожалуйста, введите число.")
    
    data = await state.get_data()
    name = data['name']
    count = int(message.text)
    
    if count <= 0:
        return await message.answer("Количество человек должно быть больше нуля.")

    conn = connect_db()
    if not conn:
        await message.answer("Произошла ошибка при подключении к базе данных.")
        return

    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO orders (name, max_people) VALUES (%s, %s) RETURNING id", (name, count))
        order_id = cur.fetchone()[0] # Получаем ID созданного заказа
        conn.commit()
        
        await state.clear()
        await message.answer(f"Заказ '<b>{name}</b>' успешно создан на {count} человек!")

        # Отправляем уведомление всем пользователям о новом заказе
        order_text = f"📢 <b>Новый заказ!</b>\n\nЗаказ: <b>{name}</b>\nНужно человек: <b>{count}</b>"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Записаться", callback_data=f"join_{order_id}")]
        ])
        await notify_all_users(order_text, kb)
        
        # Обновляем список в чате админа (если админ захочет посмотреть сразу)
        await message.answer("Список заказов обновлен.", reply_markup=get_admin_kb())

    except Exception as e:
        logging.error(f"Ошибка при создании заказа в БД: {e}")
        conn.rollback()
        await message.answer("Произошла ошибка при создании заказа.")
    finally:
        cur.close()
        conn.close()


# 2. ПРОСМОТР СПИСКА (АДМИН И ПОЛЬЗОВАТЕЛЬ)
@dp.message(F.text == "📜 Список заказов")
async def cmd_list(message: types.Message):
    conn = connect_db()
    if not conn:
        await message.answer("Не удалось получить список заказов. Попробуйте позже.")
        return

    cur = conn.cursor()
    try:
        cur.execute("SELECT id, name, max_people, current_people FROM orders ORDER BY id")
        orders = cur.fetchall()
        
        if not orders:
            await message.answer("Активных заказов пока нет.")
            return

        for order_id, name, max_p, curr_p in orders:
            # Проверяем, записан ли уже этот пользователь
            cur.execute("SELECT 1 FROM user_orders WHERE user_id = %s AND order_id = %s", (message.from_user.id, order_id))
            is_joined = cur.fetchone()

            text = f"Заказ: <b>{name}</b>\nСобрано: <b>{curr_p}</b> из <b>{max_p}</b>"
            
            buttons = []
            
            if curr_p >= max_p: # Если мест нет
                text += "\n❗️ <b>Мест нет!</b>" # Добавляем уведомление
                # Только админ видит кнопку удаления, если мест нет
                if message.from_user.id == ADMIN_ID:
                     buttons.append([InlineKeyboardButton(text="❌ Удалить заказ", callback_data=f"del_{order_id}")])
            else: # Если места есть
                # Кнопка удаления для админа всегда, если заказ не удален
                if message.from_user.id == ADMIN_ID:
                    buttons.append([InlineKeyboardButton(text="❌ Удалить заказ", callback_data=f"del_{order_id}")])
                
                if is_joined:
                    buttons.append([InlineKeyboardButton(text="🔙 Отменить запись", callback_data=f"leave_{order_id}")])
                else:
                    buttons.append([InlineKeyboardButton(text="✅ Записаться", callback_data=f"join_{order_id}")])
            
            kb = InlineKeyboardMarkup(inline_keyboard=buttons if buttons else None) # Если нет кнопок, то без reply_markup
            await message.answer(text, reply_markup=kb)
    except Exception as e:
        logging.error(f"Ошибка при получении списка заказов: {e}")
        await message.answer("Произошла ошибка при получении списка заказов.")
    finally:
        cur.close()
        conn.close()

# 3. ЗАПИСАТЬСЯ
@dp.callback_query(F.data.startswith("join_"))
async def join_order(callback: types.CallbackQuery):
    order_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    
    conn = connect_db()
    if not conn:
        await callback.answer("Не удалось записаться. Попробуйте позже.", show_alert=True)
        return

    cur = conn.cursor()
    try:
        cur.execute("SELECT name, max_people, current_people FROM orders WHERE id = %s", (order_id,))
        order = cur.fetchone()
        
        if not order:
            await callback.answer("Заказ уже удален.", show_alert=True)
            try: await callback.message.delete()
            except Exception: pass # Сообщение могло быть уже удалено
            return

        name, max_p, curr_p = order
        if curr_p >= max_p:
            await callback.answer("Мест больше нет!", show_alert=True)
            # Обновляем сообщение, чтобы показать "Мест нет!"
            new_kb_buttons = []
            if callback.from_user.id == ADMIN_ID:
                 new_kb_buttons.append([InlineKeyboardButton(text="❌ Удалить заказ", callback_data=f"del_{order_id}")])
            new_kb = InlineKeyboardMarkup(inline_keyboard=new_kb_buttons if new_kb_buttons else None)
            await callback.message.edit_text(f"Заказ: <b>{name}</b>\nСобрано: <b>{curr_p}</b> из <b>{max_p}</b>\n❗️ <b>Мест нет!</b>", reply_markup=new_kb)
            return

        # Проверяем, не записан ли уже пользователь
        cur.execute("SELECT 1 FROM user_orders WHERE user_id = %s AND order_id = %s", (user_id, order_id))
        if cur.fetchone():
            await callback.answer("Вы уже записаны на этот заказ!", show_alert=True)
            return

        cur.execute("INSERT INTO user_orders (user_id, order_id) VALUES (%s, %s)", (user_id, order_id))
        cur.execute("UPDATE orders SET current_people = current_people + 1 WHERE id = %s RETURNING current_people", (order_id,))
        new_curr_p = cur.fetchone()[0] # Получаем обновленное значение
        conn.commit()
        await callback.answer("Вы записались!")
        
        # Обновляем сообщение
        new_kb_buttons = []
        
        if new_curr_p >= max_p: # Если мест больше нет
            text = f"Заказ: <b>{name}</b>\nСобрано: <b>{new_curr_p}</b> из <b>{max_p}</b>\n❗️ <b>Мест нет!</b>"
            if callback.from_user.id == ADMIN_ID: # Если это админ, добавляем кнопку удаления
                new_kb_buttons.append([InlineKeyboardButton(text="❌ Удалить заказ", callback_data=f"del_{order_id}")])
        else: # Если места еще есть
            text = f"Заказ: <b>{name}</b>\nСобрано: <b>{new_curr_p}</b> из <b>{max_p}</b>"
            new_kb_buttons.append([InlineKeyboardButton(text="🔙 Отменить запись", callback_data=f"leave_{order_id}")])
            if callback.from_user.id == ADMIN_ID: # Если это админ, добавляем кнопку удаления
                new_kb_buttons.append([InlineKeyboardButton(text="❌ Удалить заказ", callback_data=f"del_{order_id}")])

        new_kb = InlineKeyboardMarkup(inline_keyboard=new_kb_buttons if new_kb_buttons else None)
        await callback.message.edit_text(text, reply_markup=new_kb)
        
        # Уведомляем админа
        user_info = callback.from_user.username or callback.from_user.first_name
        await bot.send_message(ADMIN_ID, f"Пользователь <b>{user_info}</b> (ID: <code>{user_id}</code>) записался на заказ <b>{name}</b>.")

    except Exception as e:
        logging.error(f"Ошибка при записи на заказ {order_id}: {e}")
        conn.rollback()
        await callback.answer("Произошла ошибка при записи на заказ.", show_alert=True)
    finally:
        cur.close()
        conn.close()

# 4. ОТМЕНИТЬ ЗАПИСЬ
@dp.callback_query(F.data.startswith("leave_"))
async def leave_order(callback: types.CallbackQuery):
    order_id = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    
    conn = connect_db()
    if not conn:
        await callback.answer("Не удалось отменить запись. Попробуйте позже.", show_alert=True)
        return

    cur = conn.cursor()
    try:
        # Проверяем, записан ли пользователь
        cur.execute("SELECT 1 FROM user_orders WHERE user_id = %s AND order_id = %s", (user_id, order_id))
        if not cur.fetchone():
            await callback.answer("Вы не записаны на этот заказ.", show_alert=True)
            return
            
        cur.execute("DELETE FROM user_orders WHERE user_id = %s AND order_id = %s", (user_id, order_id))
        cur.execute("UPDATE orders SET current_people = current_people - 1 WHERE id = %s RETURNING name, max_people, current_people", (order_id,))
        order_data = cur.fetchone()
        conn.commit()
        
        await callback.answer("Запись отменена.")
        
        if order_data: # Проверяем, что заказ все еще существует
            name, max_p, curr_p = order_data
            
            new_kb_buttons = []
            text = f"Заказ: <b>{name}</b>\nСобрано: <b>{curr_p}</b> из <b>{max_p}</b>"

            # Добавляем кнопку удаления для админа
            if callback.from_user.id == ADMIN_ID:
                new_kb_buttons.append([InlineKeyboardButton(text="❌ Удалить заказ", callback_data=f"del_{order_id}")])

            if curr_p >= max_p: # Если мест всё равно нет
                 text += "\n❗️ <b>Мест нет!</b>"
            else: # Если после отписки появились места
                new_kb_buttons.append([InlineKeyboardButton(text="✅ Записаться", callback_data=f"join_{order_id}")])
            
            new_kb = InlineKeyboardMarkup(inline_keyboard=new_kb_buttons if new_kb_buttons else None)
            await callback.message.edit_text(text, reply_markup=new_kb)
        else: # Если заказ был удален, пока пользователь отписывался (хотя UPDATE с RETURNING должен был это предотвратить)
            try: await callback.message.delete()
            except Exception: pass # Сообщение могло быть уже удалено
    
    except Exception as e:
        logging.error(f"Ошибка при отмене записи на заказ {order_id}: {e}")
        conn.rollback()
        await callback.answer("Произошла ошибка при отмене записи.", show_alert=True)
    finally:
        cur.close()
        conn.close()

# 5. УДАЛЕНИЕ ЗАКАЗА (АДМИН)
@dp.callback_query(F.data.startswith("del_"))
async def delete_order(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("У вас нет прав для удаления заказов.", show_alert=True)
        return
    
    order_id = int(callback.data.split("_")[1])
    conn = connect_db()
    if not conn:
        await callback.answer("Не удалось удалить заказ. Попробуйте позже.", show_alert=True)
        return

    cur = conn.cursor()
    try:
        # Проверяем, существует ли заказ
        cur.execute("SELECT name FROM orders WHERE id = %s", (order_id,))
        order_name = cur.fetchone()
        if not order_name:
            await callback.answer("Этот заказ уже удален.", show_alert=True)
            try: await callback.message.delete()
            except Exception: pass
            return
        
        order_name = order_name[0]

        cur.execute("DELETE FROM orders WHERE id = %s", (order_id,))
        # удаление связанных записей в user_orders происходит автоматически из-за ON DELETE CASCADE
        conn.commit()
        
        await callback.message.delete() # Удаляем сообщение с кнопками
        await callback.answer(f"Заказ '{order_name}' удален.")
    except Exception as e:
        logging.error(f"Ошибка при удалении заказа {order_id}: {e}")
        conn.rollback()
        await callback.answer("Произошла ошибка при удалении заказа.", show_alert=True)
    finally:
        cur.close()
        conn.close()

# --- ЗАПУСК ---
async def main():
    init_db() # Инициализируем базу данных при запуске
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
