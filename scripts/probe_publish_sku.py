# -*- coding: utf-8 -*-
"""探测闲鱼发布页规格交互流 v4（真实鼠标点击，草稿态新 tab，不点发布）。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("LOCAL_CLIENT_MODE", "true")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.utils.browser_client import connect_sync  # noqa: E402

PUBLISH_URL = "https://www.goofish.com/publish"

ADD_JS = r"""
() => {
  const spans = Array.from(document.querySelectorAll('span'));
  const hits = spans.filter(s => (s.textContent || '').includes('添加规格类型'));
  for (const span of hits) {
    let el = span;
    for (let i = 0; i < 6 && el; i++) {
      el = el.parentElement;
      if (!el) break;
      if (el.tagName === 'BUTTON') { el.click(); return true; }
    }
  }
  return false;
}
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", default="2650048193")
    args = parser.parse_args()

    session = connect_sync(None, f"account:{args.account}")
    if session is None:
        print(json.dumps({"error": "connect_sync 未连上比特"}, ensure_ascii=True))
        return 1
    page = session.context.new_page()
    result: dict = {"account": args.account}
    try:
        page.goto(PUBLISH_URL, wait_until="domcontentloaded", timeout=60000)
        for _ in range(6):
            time.sleep(4)
            text = page.evaluate("() => document.body.innerText") or ""
            if "添加首图" in text or "宝贝图片" in text:
                break
        result["url"] = page.url

        # 添加两组规格类型（JS 点击已验证有效）
        result["add1"] = page.evaluate(ADD_JS)
        time.sleep(2)
        result["add2"] = page.evaluate(ADD_JS)
        time.sleep(2)

        # 完整 dump 规格容器（长 HTML）
        result["containerHtml"] = page.evaluate(r"""
        () => {
          const c = document.querySelector('.propertyContainer--aBCy8m8b');
          return c ? c.outerHTML.replace(/\s+/g, ' ').slice(0, 3000) : null;
        }
        """)

        # 尝试多种方式打开第一个规格类型下拉
        result["openTry"] = page.evaluate(r"""
        () => {
          const input = document.querySelector('#itemProperties_0_propertyName');
          if (!input) return { ok: false, reason: 'no input' };
          input.focus();
          input.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
          return { ok: true };
        }
        """)
        time.sleep(2)
        result["dropdownById"] = page.evaluate(r"""
        () => {
          const dd = document.querySelector('#itemProperties_0_propertyName_list');
          if (!dd) return { exists: false };
          return {
            exists: true,
            html: dd.outerHTML.replace(/\s+/g, ' ').slice(0, 2000),
            options: Array.from(dd.querySelectorAll('[role="option"], .ant-select-item-option')).map(o => (o.textContent || '').trim().slice(0, 30)),
          };
        }
        """)
        result["bodyHasDropdown"] = page.evaluate(r"""
        () => {
          const dds = Array.from(document.querySelectorAll('.ant-select-dropdown'));
          return dds.map(d => ({ cls: d.className.slice(0, 80), hidden: d.className.includes('hidden'), text: (d.textContent || '').trim().slice(0, 120) }));
        }
        """)

        # 浮层选项结构
        result["optionHtml"] = page.evaluate(r"""
        () => {
          const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => !d.className.includes('hidden'));
          if (!dd) return null;
          return Array.from(dd.querySelectorAll('.ant-select-item-option')).slice(0, 3)
            .map(o => o.outerHTML.replace(/\s+/g, ' ').slice(0, 400));
        }
        """)

        # 选「颜色」
        result["pickColor"] = page.evaluate(r"""
        () => {
          const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => !d.className.includes('hidden'));
          if (!dd) return { ok: false, reason: 'no dropdown' };
          const opts = Array.from(dd.querySelectorAll('.ant-select-item-option'));
          const target = opts.find(o => (o.getAttribute('aria-label') || o.textContent || '').trim() === '颜色');
          if (!target) return { ok: false, options: opts.map(o => (o.getAttribute('aria-label') || o.textContent || '').trim().slice(0, 20)) };
          target.click();
          return { ok: true };
        }
        """)
        time.sleep(2)
        result["inputsContainerAfterPick"] = page.evaluate(r"""
        () => {
          const cont = document.querySelector('.propertyContainer--aBCy8m8b');
          if (!cont) return null;
          const inputs = cont.querySelector('.inputsContainer--XXgKAHnL');
          return inputs ? inputs.outerHTML.replace(/\s+/g, ' ').slice(0, 1500) : null;
        }
        """)
        result["bodyTextAfterPick"] = (page.evaluate("() => document.body.innerText") or "").replace("\n", " ")[200:900]

        # React 受控输入填值
        result["fillRed"] = page.evaluate(r"""
        () => {
          const input = document.querySelector('#itemProperties_0_propertyValues_0_propertyValue');
          if (!input) return { ok: false, reason: 'no input' };
          const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
          setter.call(input, '红');
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
          return { ok: true, value: input.value };
        }
        """)
        time.sleep(2)
        result["afterFillRed"] = page.evaluate(r"""
        () => {
          const cont = document.querySelector('.propertyContainer--aBCy8m8b');
          const out = { inputs: [], text: (document.body.innerText || '').replace(/\n/g, ' ').slice(200, 1200) };
          if (cont) {
            out.inputs = Array.from(cont.querySelectorAll('input')).map(i => ({
              id: i.id, placeholder: i.getAttribute('placeholder'), value: i.value, cls: String(i.className).slice(0, 80),
            }));
          }
          // 页面所有按钮文本（找 添加/删除/值 相关）
          out.buttons = Array.from(document.querySelectorAll('button')).map(b => (b.textContent || '').trim().slice(0, 20)).filter(t => t && t.length < 15).slice(0, 40);
          return out;
        }
        """)
        # 第二组：打开 itemProperties_1_propertyName 下拉 → 选尺码 → 填 L → dump SKU 表
        result["openSelect1"] = page.evaluate(r"""
        () => {
          const input = document.querySelector('#itemProperties_1_propertyName');
          if (!input) return { ok: false };
          input.focus();
          input.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
          return { ok: true };
        }
        """)
        time.sleep(1.5)
        result["pickSize"] = page.evaluate(r"""
        () => {
          const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => !d.className.includes('hidden'));
          if (!dd) return { ok: false, reason: 'no dropdown' };
          const opts = Array.from(dd.querySelectorAll('.ant-select-item-option'));
          const target = opts.find(o => (o.getAttribute('aria-label') || o.title || o.textContent || '').trim() === '尺码');
          if (!target) return { ok: false, options: opts.map(o => (o.getAttribute('aria-label') || o.title || '').trim().slice(0, 20)) };
          target.click();
          return { ok: true };
        }
        """)
        time.sleep(2)
        result["fillL"] = page.evaluate(r"""
        () => {
          const input = document.querySelector('#itemProperties_1_propertyValues_0_propertyValue');
          if (!input) return { ok: false, reason: 'no input' };
          const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
          setter.call(input, 'L');
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
          return { ok: true, value: input.value };
        }
        """)
        time.sleep(2)
        result["finalDump"] = page.evaluate(r"""
        () => {
          const out = { skuTables: [], inputs: [], buttons: [], bodyText: '' };
          out.bodyText = (document.body.innerText || '').replace(/\n/g, ' ').slice(0, 1600);
          for (const el of document.querySelectorAll('table')) {
            const t = (el.textContent || '').trim().replace(/\s+/g, ' ');
            if (/规格|价格|库存/.test(t)) out.skuTables.push(el.outerHTML.replace(/\s+/g, ' ').slice(0, 1800));
          }
          // 所有带 价格/库存 字样的区域
          for (const el of document.querySelectorAll('*')) {
            const own = Array.from(el.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
            if ((own === '库存' || own === '价格' || own === '规格') && el.children.length <= 2) {
              const r = el.getBoundingClientRect();
              if (r.width > 4 && r.height > 4 && out.inputs.length < 30) {
                out.inputs.push({ tag: el.tagName, cls: String(el.className).slice(0, 100), text: own, rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)] });
              }
            }
          }
          out.buttons = Array.from(document.querySelectorAll('button')).map(b => (b.textContent || '').trim().slice(0, 16)).filter(t => t && t.length <= 14).slice(0, 50);
          return out;
        }
        """)
        # 失焦提交 + 重查 tbody
        result["blurAll"] = page.evaluate(r"""
        () => {
          const ids = ['itemProperties_0_propertyValues_0_propertyValue', 'itemProperties_1_propertyValues_0_propertyValue'];
          for (const id of ids) {
            const el = document.getElementById(id);
            if (el) { el.blur(); el.dispatchEvent(new Event('blur', { bubbles: true })); }
          }
          return true;
        }
        """)
        time.sleep(2)
        # SKU 表 tbody 完整结构（价格/库存输入框）
        result["skuTbody"] = page.evaluate(r"""
        () => {
          for (const el of document.querySelectorAll('table')) {
            const t = (el.textContent || '').trim().replace(/\s+/g, ' ');
            if (/规格|价格|库存/.test(t)) {
              const tbody = el.querySelector('tbody');
              const cells = [];
              if (tbody) {
                for (const tr of tbody.querySelectorAll('tr')) {
                  cells.push(Array.from(tr.querySelectorAll('td')).map(td => td.outerHTML.replace(/\s+/g, ' ').slice(0, 400)));
                }
              }
              return { bodyHtml: (tbody ? tbody.outerHTML.replace(/\s+/g, ' ') : '').slice(0, 2500), cells };
            }
          }
          return null;
        }
        """)
        result["valueInputsState"] = page.evaluate(r"""
        () => {
          return Array.from(document.querySelectorAll('.propertyContainer--aBCy8m8b input.ant-input')).map(i => ({
            id: i.id, value: i.value, placeholder: i.getAttribute('placeholder'), cls: String(i.className).slice(0, 90),
          }));
        }
        """)
        # 页面所有 table（可能表头/内容分离）及规格区完整 HTML
        result["allTables"] = page.evaluate(r"""
        () => {
          return Array.from(document.querySelectorAll('table')).map(t => ({
            text: (t.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 200),
            html: t.outerHTML.replace(/\s+/g, ' ').slice(0, 900),
          }));
        }
        """)
        result["specAreaHtml"] = page.evaluate(r"""
        () => {
          const c = document.querySelector('.propertyContainer--aBCy8m8b');
          return c ? c.parentElement.outerHTML.replace(/\s+/g, ' ').slice(0, 4000) : null;
        }
        """)
        # SKU 行内价格/库存输入框 id
        result["skuRowInputs"] = page.evaluate(r"""
        () => {
          const tbody = document.querySelector('tbody.ant-table-tbody');
          if (!tbody) return null;
          const row = tbody.querySelector('tr.ant-table-row');
          if (!row) return null;
          return {
            rowKey: row.getAttribute('data-row-key'),
            inputs: Array.from(row.querySelectorAll('input')).map(i => ({
              id: i.id, placeholder: i.getAttribute('placeholder'), cls: String(i.className).slice(0, 100),
            })),
            cellsHtml: Array.from(row.querySelectorAll('td')).map(td => td.outerHTML.replace(/\s+/g, ' ').slice(0, 500)),
          };
        }
        """)
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)[:400]
    finally:
        try:
            page.close()
        except Exception:  # noqa: BLE001
            pass
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
