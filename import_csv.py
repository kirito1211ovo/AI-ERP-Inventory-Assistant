import pymysql
import pandas as pd

# 1. 用 pandas 读取同目录下的 products.csv
df = pd.read_csv('products.csv')
print(f"📄 从 CSV 读取到 {len(df)} 条待导入数据")

# 2. 连接数据库
conn = pymysql.connect(
    host='localhost',
    user='erp_user',
    password='123456',
    database='erp_db'
)
cursor = conn.cursor()

try:
    # 3. 把 DataFrame 转换成元组列表，批量插入
    data = list(zip(df['name'], df['price'], df['stock']))
    cursor.executemany("INSERT INTO products (name, price, stock) VALUES (%s, %s, %s);", data)
    conn.commit()
    print(f"✅ CSV 数据导入成功！共插入了 {cursor.rowcount} 条新数据。")
except Exception as e:
    print(f"❌ 导入失败: {e}")
    conn.rollback()
finally:
    conn.close()
