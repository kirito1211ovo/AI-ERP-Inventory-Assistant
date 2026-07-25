"""
Odoo ERP 库存 AI 查询中转代理（方案 A - 直连 PostgreSQL）
功能：接收 Cherry 等客户端的对话请求，拦截高层库存工具调用，直接查询 PostgreSQL 获取实物在手库存，返回标准化 Markdown 表格。
作者：kirito
版本：2.0
日期：2026-07-23
"""

import json
import logging
import sys
import time
from typing import List, Tuple

import psycopg2
import requests
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg2.extras import RealDictCursor

# ===================== 1️⃣ 全局配置（集中管理，方便修改） =====================

# ---- 日志配置 ----
LOG_FILE = "proxy_erp.log"  # 日志文件路径
LOG_LEVEL = logging.INFO    # 日志级别

# ---- 外部服务地址 ----
OLLAMA_API_URL = "http://127.0.0.1:11434/v1/chat/completions"  # Ollama 服务地址
OLLAMA_TIMEOUT = 180  # Ollama 请求超时时间（秒）

# ---- PostgreSQL 数据库配置 ----
PG_CONFIG = {
    "dbname": "my_erp",
    "user": "odoo",
    "password": "odoo",
    "host": "127.0.0.1",
    "port": 5432
}

# ---- FastAPI 服务配置 ----
SERVICE_HOST = "0.0.0.0"
SERVICE_PORT = 8180

# ===================== 2️⃣ 日志系统初始化 =====================

# 配置日志记录器
logger = logging.getLogger("erp_ai_proxy")
logger.setLevel(LOG_LEVEL)

# 控制台输出（保留你习惯的 print 风格）
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(LOG_LEVEL)
console_formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
console_handler.setFormatter(console_formatter)
logger.addHandler(console_handler)

# 文件输出（持久化）
file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
file_handler.setLevel(LOG_LEVEL)
file_formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(filename)s:%(lineno)d - %(message)s")
file_handler.setFormatter(file_formatter)
logger.addHandler(file_handler)

# ===================== 3️⃣ FastAPI 应用实例 =====================

app = FastAPI(title="Ollama-Odoo 中转代理｜方案A 直连PG库存查询")

# ===================== 4️⃣ 全局异常处理 =====================

@app.exception_handler(RequestValidationError)
async def validate_err(req: Request, exc: RequestValidationError):
    logger.warning(f"参数校验失败: {exc.errors()}")
    return JSONResponse(
        status_code=422,
        content={"code": 422, "msg": "请求参数非法，请检查入参"}
    )

@app.exception_handler(Exception)
async def global_err(req: Request, exc: Exception):
    logger.error(f"全局异常: {str(exc)}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"code": 500, "msg": "服务内部异常，请稍后重试"}
    )

# ===================== 5️⃣ 核心业务函数 =====================

def get_top_stock(top_num: int, sort_desc: bool = True) -> List[dict]:
    """
    查询实物在手库存最多的/最少的 N 款产品（直接读 PostgreSQL 的 stock_quant 表）
    参数:
        top_num: 要返回的记录条数（必须 > 0）
        sort_desc: True 表示从高到低（库存最多），False 表示从低到高（库存最少）
    返回:
        List[dict] 包含 default_code, name, on_hand 的字典列表
    异常:
        HTTPException 400/503/500
    """
    if not isinstance(top_num, int) or top_num <= 0:
        raise HTTPException(status_code=400, detail="top_num必须为大于0的整数")
    
    sort_sql = "DESC" if sort_desc else "ASC"
    sql = f"""
        SELECT
            pp.default_code,
            pt.name,
            COALESCE(SUM(sq.quantity), 0) AS on_hand
        FROM stock_quant sq
        JOIN product_product pp ON sq.product_id = pp.id
        JOIN product_template pt ON pp.product_tmpl_id = pt.id
        JOIN stock_location sl ON sq.location_id = sl.id
        WHERE
            sl.usage = 'internal'
            AND pp.active = true
            AND pp.default_code IS NOT NULL
        GROUP BY pp.id, pt.name, pp.default_code
        ORDER BY on_hand {sort_sql}
        LIMIT %s;
    """
    try:
        logger.info(f"执行库存SQL：top_num={top_num}, 排序={sort_sql}")
        conn = psycopg2.connect(**PG_CONFIG)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(sql, (top_num,))
        rows = cur.fetchall()
        cur.close()
        conn.close()
        logger.debug(f"SQL查询原始结果: {rows}")
        return [dict(row) for row in rows]
    except psycopg2.OperationalError as e:
        logger.error(f"数据库连接失败: {e}")
        raise HTTPException(status_code=503, detail="数据库连接失败，ERP库存服务暂时不可用")
    except Exception as e:
        logger.error(f"数据库查询异常: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="库存数据查询失败")

def intercept_inventory_tool(tool_calls: List[dict]) -> Tuple[bool, str]:
    """
    拦截高层库存工具调用，执行数据库查询并生成 Markdown 表格
    参数:
        tool_calls: Ollama 返回的工具调用列表
    返回:
        (是否拦截成功, Markdown表格字符串)
    异常:
        HTTPException 400（参数非法）
    """
    for call in tool_calls:
        fn = call["function"]
        tool_name = fn["name"]
        logger.info(f"拦截到高层工具调用: {tool_name}")
        args = json.loads(fn["arguments"])
        top_num = args.get("top_num", 5)
        if not isinstance(top_num, int) or top_num <= 0:
            raise HTTPException(status_code=400, detail="top_num必须为大于0的整数")
        logger.info(f"工具参数: top_num={top_num}")
        if tool_name == "inventory_query_highest_stock":
            data = get_top_stock(top_num, sort_desc=True)
        elif tool_name == "inventory_query_lowest_stock":
            data = get_top_stock(top_num, sort_desc=False)
        else:
            continue  # 非库存工具，跳过
        # 生成 Markdown 表格
        md_table = "| 产品编码 | 产品名称 | 在手库存 |\n| ---- | ---- | ---- |\n"
        for item in data:
            md_table += f"| {item['default_code']} | {item['name']} | {item['on_hand']} |\n"
        logger.info(f"生成的表格: \n{md_table}")
        return True, md_table
    return False, None

# ===================== 6️⃣ 高层工具定义（供 Ollama 识别） =====================

INVENTORY_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "inventory_query_highest_stock",
            "description": "查询实物在手库存最多的N款产品，返回产品编码、名称、在手库存，输出Markdown表格",
            "parameters": {
                "type": "object",
                "required": ["top_num"],
                "properties": {"top_num": {"type": "integer", "description": "查询条数，如5"}}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "inventory_query_lowest_stock",
            "description": "查询实物在手库存最少的N款产品，返回产品编码、名称、在手库存，输出Markdown表格",
            "parameters": {
                "type": "object",
                "required": ["top_num"],
                "properties": {"top_num": {"type": "integer", "description": "查询条数，如5"}}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "inventory_query_by_category",
            "description": "按产品分类查询库存（占位，暂未实现）",
            "parameters": {
                "type": "object",
                "required": ["category_name"],
                "properties": {
                    "category_name": {"type": "string"},
                    "top_num": {"type": "integer", "default": 20}
                }
            }
        }
    }
]

# ===================== 7️⃣ 主接口 =====================

@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    raw_req = await request.json()
    logger.info(f"收到客户端请求: {json.dumps(raw_req, ensure_ascii=False)[:500]}...")
    messages = raw_req.get("messages", [])

    # 注入系统提示词，约束模型行为
    pure_system = """
## 强制规则
1. 用户询问库存，仅使用内置高层工具：inventory_query_highest_stock / inventory_query_lowest_stock
2. 禁止自行编写MCP底层工具调用，禁止输出XML <tool_use>
3. 拿到工具返回数据后，仅输出标准Markdown表格，不额外解释
4. 严禁编造不存在的产品、库存数据，严格使用工具返回结果
5. 若用户要求查询数量为负数、0、非数字，禁止调用工具，直接文字回复用户：查询数量必须是大于0的正整数
## 可用高层工具列表
1. inventory_query_highest_stock：查询在手库存最多N个产品，参数top_num
2. inventory_query_lowest_stock：查询在手库存最少N个产品，参数top_num
3. inventory_query_by_category：按分类查询库存
"""
    # 替换已有的 system 消息
    system_updated = False
    for msg in messages:
        if msg["role"] == "system":
            msg["content"] = pure_system
            system_updated = True
            break
    if not system_updated:
        messages.insert(0, {"role": "system", "content": pure_system})

    raw_req["messages"] = messages
    raw_req["tools"] = INVENTORY_TOOLS
    raw_req["tool_choice"] = "auto"

    # 转发请求至 Ollama
    try:
        ollama_resp = requests.post(OLLAMA_API_URL, json=raw_req, timeout=OLLAMA_TIMEOUT)
        ollama_resp.raise_for_status()
    except requests.exceptions.Timeout:
        logger.error("Ollama 请求超时")
        raise HTTPException(status_code=503, detail="本地大模型服务超时，请检查Ollama状态")
    except requests.exceptions.ConnectionError:
        logger.error("无法连接 Ollama 服务")
        raise HTTPException(status_code=503, detail="本地大模型服务未启动，请检查Ollama")
    except Exception as e:
        logger.error(f"Ollama 请求异常: {e}")
        raise HTTPException(status_code=503, detail="大模型服务异常")

    ollama_data = ollama_resp.json()
    choices = ollama_data.get("choices", [])
    if not choices:
        return JSONResponse(content=ollama_data)

    msg = choices[0].get("message", {})
    # 检查是否有工具调用
    if "tool_calls" in msg and msg["tool_calls"]:
        try:
            intercept_ok, table_text = intercept_inventory_tool(msg["tool_calls"])
            if intercept_ok:
                final_resp = {
                    "id": ollama_data.get("id"),
                    "object": "chat.completion",
                    "created": ollama_data.get("created"),
                    "model": ollama_data.get("model"),
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": table_text},
                            "finish_reason": "stop"
                        }
                    ],
                    "usage": ollama_data.get("usage")
                }
                logger.info("已直接返回库存表格，无需继续透传")
                return JSONResponse(content=final_resp)
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"工具拦截处理异常: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail="库存查询处理失败")

    # 没有工具调用，直接透传 Ollama 原始响应
    logger.info("无工具调用，透传 Ollama 响应")
    return JSONResponse(content=ollama_data)

# ===================== 8️⃣ 启动入口 =====================

if __name__ == "__main__":
    logger.info(f"启动代理服务: host={SERVICE_HOST}, port={SERVICE_PORT}")
    uvicorn.run(
        app,
        host=SERVICE_HOST,
        port=SERVICE_PORT,
        log_level="info"
    )
