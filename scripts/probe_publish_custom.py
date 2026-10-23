# -*- coding: utf-8 -*-
"""探测发布页「自定义规格类型」流程（草稿态新 tab，不点发布）。"""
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
        # 添加一组规格
        page.evaluate(r"""
        () => {
          const span = Array.from(document.querySelectorAll('span')).find(s => (s.textContent || '').includes('添加规格类型'));
          let el = span;
          for (let i = 0; i < 6 && el; i++) {
            el = el.parentElement;
            if (el && el.tagName === 'BUTTON') { el.click(); return; }
          }
        }
        """)
        time.sleep(2)
        # 打开类型下拉 → 选「无合适选项？输入自定义类型」
        page.evaluate(r"""
        () => {
          const input = document.querySelector('#itemProperties_0_propertyName');
          input.focus();
          input.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
        }
        """)
        time.sleep(1.5)
        result["customOptions"] = page.evaluate(r"""
        () => {
          const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => !d.className.includes('hidden'));
          if (!dd) return null;
          return { fullHtml: dd.outerHTML.replace(/\s+/g, ' ').slice(0, 2500) };
        }
        """)
        result["pickCustom"] = page.evaluate(r"""
        () => {
          const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => !d.className.includes('hidden'));
          if (!dd) return { ok: false };
          const all = Array.from(dd.querySelectorAll('*'));
          const target = all.find(o => /自定义/.test(o.textContent || '') && (o.children.length <= 1));
          if (!target) return { ok: false, count: all.length };
          target.click();
          return { ok: true, tag: target.tagName, cls: String(target.className).slice(0, 120) };
        }
        """)
        time.sleep(2)
        # 自定义模式：再次打开下拉输入类型名
        result["reopen"] = page.evaluate(r"""
        () => {
          const input = document.querySelector('#itemProperties_0_propertyName');
          if (!input) return { ok: false };
          input.focus();
          input.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
          return { ok: true };
        }
        """)
        time.sleep(1.5)
        result["typeCustom2"] = page.evaluate(r"""
        () => {
          const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => !d.className.includes('hidden'));
          if (dd) {
            const target = Array.from(dd.querySelectorAll('*')).find(o => /自定义/.test(o.textContent || '') && o.children.length <= 1);
            if (target) { target.click(); return { step: 'clicked-diy-again', ok: true }; }
          }
          return { step: 'no-diy', ok: false };
        }
        """)
        time.sleep(2)
        result["afterDiyAgain"] = page.evaluate(r"""
        () => {
          const cont = document.querySelector('.propertyContainer--aBCy8m8b');
          return {
            inputs: cont ? Array.from(cont.querySelectorAll('input')).map(i => ({ id: i.id, placeholder: i.getAttribute('placeholder'), value: i.value, readonly: i.readOnly })) : [],
            titleHtml: cont ? (cont.querySelector('.propertyTitle--dH1yLTML') || {}).outerHTML.replace(/\s+/g, ' ').slice(0, 900) : null,
          };
        }
        """)
        # 若有新输入框则填"套餐"
        result["fillDiyInput"] = page.evaluate(r"""
        () => {
          const cont = document.querySelector('.propertyContainer--aBCy8m8b');
          const candidates = cont ? Array.from(cont.querySelectorAll('input')).filter(i => i.id !== 'itemProperties_0_propertyName') : [];
          if (!candidates.length) return { ok: false, count: 0 };
          const input = candidates[0];
          const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
          setter.call(input, '套餐');
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
          return { ok: true, id: input.id, placeholder: input.getAttribute('placeholder') };
        }
        """)
        time.sleep(2)
        result["afterFillDiy"] = page.evaluate(r"""
        () => {
          const cont = document.querySelector('.propertyContainer--aBCy8m8b');
          return {
            selectionText: (cont ? (cont.querySelector('.ant-select-selection-item') || {}).textContent : '') || '',
            inputs: cont ? Array.from(cont.querySelectorAll('input')).map(i => ({ id: i.id, placeholder: i.getAttribute('placeholder'), value: i.value })) : [],
            containerText: cont ? (cont.textContent || '').replace(/\s+/g, ' ').slice(0, 300) : '',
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
