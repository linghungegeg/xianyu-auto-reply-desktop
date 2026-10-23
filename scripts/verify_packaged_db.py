# -*- coding: utf-8 -*-
"""验证打包产物内空库 schema。"""
import sqlite3

con = sqlite3.connect(r"release\懒人铺货\resources\app\data\app.sqlite")
cols = [r[1] for r in con.execute("PRAGMA table_info(xy_product_materials)")]
print("xy_product_materials 列:", cols)
print("sku_config 列存在:", "sku_config" in cols)
tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
print("表总数:", len(tables))
print("有 xy_user_settings:", "xy_user_settings" in tables)
con.close()
