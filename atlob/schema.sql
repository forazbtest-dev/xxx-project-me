CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  role TEXT NOT NULL CHECK (role IN ('customer','store','admin')),
  name TEXT NOT NULL,
  phone TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  store_type TEXT CHECK (store_type IS NULL OR store_type IN ('restaurant','pharmacy','market','cafe','other')),
  address TEXT NOT NULL DEFAULT '',
  profile_image TEXT,
  balance INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0),
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);

-- سجل كل حركة فلوس (دفتر حسابات لا يتعدل)
CREATE TABLE IF NOT EXISTS wallet_tx (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL,
  amount INTEGER NOT NULL,
  balance_after INTEGER NOT NULL,
  ref TEXT,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);
CREATE INDEX IF NOT EXISTS idx_tx_user ON wallet_tx(user_id, id DESC);

CREATE TABLE IF NOT EXISTS topups (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  method TEXT NOT NULL,
  amount INTEGER NOT NULL CHECK (amount > 0),
  proof_file TEXT NOT NULL,
  proof_hash TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
  approved_amount INTEGER,
  admin_note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_topups_status ON topups(status, id DESC);

CREATE TABLE IF NOT EXISTS withdrawals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  method TEXT NOT NULL,
  account TEXT NOT NULL,
  amount INTEGER NOT NULL CHECK (amount > 0),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
  admin_note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_wd_status ON withdrawals(status, id DESC);

CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  store_id INTEGER NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  price INTEGER NOT NULL CHECK (price > 0),
  category TEXT NOT NULL,
  image TEXT,
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);
CREATE INDEX IF NOT EXISTS idx_products_store ON products(store_id, is_active);
CREATE INDEX IF NOT EXISTS idx_products_cat ON products(category, is_active);

CREATE TABLE IF NOT EXISTS offers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  store_id INTEGER NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  price INTEGER NOT NULL CHECK (price > 0),
  image TEXT,
  starts_at TEXT NOT NULL,
  ends_at TEXT NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS offer_items (
  offer_id INTEGER NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  PRIMARY KEY (offer_id, product_id)
);

CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES users(id),
  store_id INTEGER NOT NULL REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','accepted','delivered','rejected','cancelled')),
  subtotal INTEGER NOT NULL,
  customer_fee INTEGER NOT NULL,
  total INTEGER NOT NULL,
  store_fee INTEGER NOT NULL,
  address TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_orders_store ON orders(store_id, status, id DESC);

CREATE TABLE IF NOT EXISTS order_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id),
  offer_id INTEGER REFERENCES offers(id),
  name TEXT NOT NULL,
  unit_price INTEGER NOT NULL,
  qty INTEGER NOT NULL CHECK (qty > 0)
);

CREATE TABLE IF NOT EXISTS likes (
  user_id INTEGER NOT NULL REFERENCES users(id),
  product_id INTEGER NOT NULL REFERENCES products(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  PRIMARY KEY (user_id, product_id)
);

CREATE TABLE IF NOT EXISTS ratings (
  user_id INTEGER NOT NULL REFERENCES users(id),
  store_id INTEGER NOT NULL REFERENCES users(id),
  stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
  comment TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  PRIMARY KEY (user_id, store_id)
);

CREATE TABLE IF NOT EXISTS complaints (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  admin_reply TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  replied_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_complaints ON complaints(status, id DESC);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);

-- طلبات استعادة كلمة السر: الأدمن بيصدر رابط مؤقت لمرة واحدة (بيتخزن مشفّر)
CREATE TABLE IF NOT EXISTS reset_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','issued','used','rejected')),
  token_hash TEXT UNIQUE,
  expires_at TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_reset_status ON reset_requests(status, id DESC);

-- سجل أمني: الدخول، عمليات الأدمن، استعادة كلمات السر
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  ip TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);
CREATE INDEX IF NOT EXISTS idx_audit ON audit_log(id DESC);

-- إشعارات داخل الموقع
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL DEFAULT 'info',
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  is_read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);
CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, is_read, id DESC);


-- محادثة مرتبطة بكل طلب: العميل وصاحب المتجر فقط يقدروا يشوفوها
CREATE TABLE IF NOT EXISTS order_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  sender_id INTEGER NOT NULL REFERENCES users(id),
  body TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);
CREATE INDEX IF NOT EXISTS idx_order_messages_order ON order_messages(order_id, id);
CREATE INDEX IF NOT EXISTS idx_products_name_active ON products(name COLLATE NOCASE, is_active, id DESC);
CREATE INDEX IF NOT EXISTS idx_users_name_active ON users(name COLLATE NOCASE, role, is_active);
CREATE INDEX IF NOT EXISTS idx_users_role_active_name ON users(role, is_active, name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_offers_store_active ON offers(store_id, is_active, ends_at);

-- فهارس الأداء: بدونها كل لايك/تقييم/بند طلب كان بيعمل مسح كامل للجدول
CREATE INDEX IF NOT EXISTS idx_likes_product ON likes(product_id);
CREATE INDEX IF NOT EXISTS idx_ratings_store ON ratings(store_id);
CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_offer_items_product ON offer_items(product_id);
CREATE INDEX IF NOT EXISTS idx_notif_user_id ON notifications(user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);
CREATE INDEX IF NOT EXISTS idx_orders_customer_store ON orders(customer_id, store_id, status);
CREATE INDEX IF NOT EXISTS idx_products_store_cat ON products(store_id, is_active, category);

-- دردشة العميل مع الصيدلية / السوبر ماركت (بديل عرض المنتجات)
CREATE TABLE IF NOT EXISTS chats (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES users(id),
  store_id INTEGER NOT NULL REFERENCES users(id),
  rev INTEGER NOT NULL DEFAULT 0,
  last_msg_id INTEGER NOT NULL DEFAULT 0,
  customer_read INTEGER NOT NULL DEFAULT 0,
  store_read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  UNIQUE (customer_id, store_id)
);
CREATE INDEX IF NOT EXISTS idx_chats_customer ON chats(customer_id, last_msg_id DESC);
CREATE INDEX IF NOT EXISTS idx_chats_store ON chats(store_id, last_msg_id DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
  sender_id INTEGER NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL DEFAULT 'text' CHECK (kind IN ('text','image','invoice')),
  body TEXT NOT NULL DEFAULT '',
  image TEXT,
  amount INTEGER,
  status TEXT CHECK (status IS NULL OR status IN ('pending','paid','cancelled')),
  order_id INTEGER REFERENCES orders(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);
CREATE INDEX IF NOT EXISTS idx_cm_chat ON chat_messages(chat_id, id);
CREATE INDEX IF NOT EXISTS idx_cm_image ON chat_messages(image) WHERE image IS NOT NULL;

-- اشتراكات إشعارات الجهاز (Web Push): بتوصّل الإشعار حتى لو الموقع مقفول
CREATE TABLE IF NOT EXISTS push_subs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  endpoint TEXT NOT NULL UNIQUE,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  ua TEXT NOT NULL DEFAULT '',
  logged_out INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  last_ok TEXT
);
CREATE INDEX IF NOT EXISTS idx_push_user ON push_subs(user_id);

-- رسائل الأدمن لكل المستخدمين (سجل بالمُرسَل)
CREATE TABLE IF NOT EXISTS broadcasts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  admin_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  audience TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '',
  recipients INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);

-- منيو المتجر بالصور (صفحات المنيو اللي بيرفعها المتجر وبتتعرض في صفحته)
CREATE TABLE IF NOT EXISTS menu_images (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  store_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  image TEXT NOT NULL,
  caption TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);
CREATE INDEX IF NOT EXISTS idx_menu_images_store ON menu_images(store_id, id);

-- إصدارات الموقع: لما الأدمن يعلن عن تحديث جديد المستخدمين بيوصلهم إشعار بلينك الموقع ولوحة تحديث
CREATE TABLE IF NOT EXISTS releases (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  version TEXT NOT NULL,
  notes TEXT NOT NULL DEFAULT '',
  admin_id INTEGER NOT NULL REFERENCES users(id),
  recipients INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
);

-- الأجهزة اللي سبق وسجّل منها المستخدم دخول: عشان ننبّهه لو دخول من جهاز جديد
CREATE TABLE IF NOT EXISTS login_devices (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  ua_hash TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '',
  last_seen TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now')),
  PRIMARY KEY (user_id, ua_hash)
);
