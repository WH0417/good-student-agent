"""Exercise the shipped language pack in Node without requiring a browser."""
from pathlib import Path
import shutil
import subprocess
import unittest


class WorkbenchLocaleTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the web language pack")
    def test_system_labels_preserve_embedded_source_text_and_round_trip(self):
        code = """
const assert = require('node:assert/strict');
const toggle = {setAttribute() {}, getAttribute() {return ''}};
global.window = {};
global.NodeFilter = {SHOW_TEXT: 4};
global.document = {documentElement: {}, cookie: '', querySelectorAll: () => [],
  createTreeWalker: () => ({nextNode: () => false}), getElementById: () => toggle};
global.localStorage = {getItem() {}, setItem() {}};
require('./web/i18n.js');
const pack = window.workbenchI18n;
const original = '正在分析：资料与设置.ppt';
assert.equal(pack.systemText(original), original);
pack.setLanguage('en');
assert.equal(pack.systemText(original), 'Analyzing: 资料与设置.ppt');
assert.equal(pack.systemText('已分析 1 页'), 'Analyzed 1 slide');
assert.equal(pack.systemText('已分析 12 页'), 'Analyzed 12 slides');
assert.equal(pack.systemText('章节例题 · 分组查询'), 'Worked example · 分组查询');
assert.equal(pack.systemText('第 2 页：本页未识别到文字，需要查看原图'),
             'Page 2: No text was recognized. Check the original image.');
assert.equal(pack.systemText('课程中指出需要核对的自定义描述'), '课程中指出需要核对的自定义描述');
pack.setLanguage('zh-CN');
assert.equal(pack.systemText('已分析 1 页'), '已分析 1 页');
"""
        subprocess.run([shutil.which("node"), "-e", code], check=True,
                       cwd=Path(__file__).resolve().parents[1], encoding="utf-8", capture_output=True)
