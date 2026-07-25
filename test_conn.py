import pymysql

try:
    conn = pymysql.connect(
        host='localhost',
        user='erp_user',
        password='123456',
        database='erp_db'
    )
    print("✅ 数据库连接成功！")
    conn.close()
except Exception as e:
    print(f"❌ 连接失败: {e}")
