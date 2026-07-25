import pymysql

# 1. 连接数据库
conn = pymysql.connect(
    host='localhost',
    user='erp_user',
    password='123456',
    database='erp_db'
)
cursor = conn.cursor()

# 2. 准备一批要插入的数据（这里模拟 ERP 系统导出的商品清单）
new_products = [
    ('华为 MateBook 16s', 8999.00, 15),
    ('联想 ThinkPad X1', 10499.00, 8),
    ('小米 15 Ultra', 5999.00, 30),
    ('OPPO Find X8', 4599.00, 25),
    ('vivo X200 Pro', 4999.00, 20)
]

try:
    # 3. executemany 是批量插入的“核武器”，比循环一条条插快几十倍
    cursor.executemany("INSERT INTO products (name, price, stock) VALUES (%s, %s, %s);", new_products)
    conn.commit()  # 提交事务，真正写入硬盘
    print(f"✅ 批量插入成功！共插入了 {cursor.rowcount} 条数据。")
except Exception as e:
    print(f"❌ 插入失败: {e}")
    conn.rollback()  # 如果出错，撤销本次操作，避免数据混乱
finally:
    conn.close()
