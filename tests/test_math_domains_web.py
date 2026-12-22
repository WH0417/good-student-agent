"""Browser checks for implicit notation in regular study text across subjects."""
from pathlib import Path
import unittest

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, 'Playwright is required')
class DomainMathTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / 'web'
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        try:
            browser = pw.chromium.launch(channel='chrome')
        except Error:
            try:
                browser = pw.chromium.launch()
            except Error:
                raise unittest.SkipTest('Chrome or Chromium is required')
        cls.addClassCleanup(browser.close)
        cls.page = browser.new_page()
        cls.page.set_content('<!doctype html><html><body></body></html>')
        cls.page.add_script_tag(path=str(root / 'vendor/katex.min.js'))
        cls.page.add_script_tag(path=str(root / 'study-math.js'))

    def scan(self, text):
        return self.page.evaluate('''text => workbenchMath.scan(text).map(({start, end, tex}) => {
            const target = document.createElement('span');
            katex.render(tex, target, {output: 'mathml', trust: false, throwOnError: true, strict: 'ignore'});
            return [text.slice(start, end), target.innerHTML];
        })''', text)

    def test_equations_keep_complete_left_and_right_sides(self):
        formulas = ['E=mc²', 'F=ma', 'PV=nRT', 'GDP=C+I+G+NX', 'pH=-log(H)', 'F=GMm/r²', 'EPS=NI/CS']
        results = self.scan('对比 ' + '，'.join(formulas) + '。')
        self.assertEqual([value for value, _ in results], formulas)
        self.assertIn('<msup>', results[0][1])
        self.assertIn('<mfrac>', results[-1][1])
        self.assertEqual(self.scan('Use PV = nRT to estimate density.')[0][0], 'PV = nRT')

    def test_quantity_units_in_relations(self):
        for expression in ('T₁=38 °C', 'v=5 m/s', 'a=9.81 m·s⁻²', 'm=3 kg', 'U=0.4 mV'):
            with self.subTest(expression=expression):
                result, = self.scan('已知' + expression + '，继续计算。')
                self.assertEqual(result[0], expression)
                self.assertIn('mathrm', result[1])

    def test_literals_code_and_orphan_scripts_stay_plain(self):
        for literal in ('x == y', 'i=i+1;', 'obj.x=1', 'arr[i]=1', 'foo = a+b', 'Math.max(x,y)',
                        'PORT=8080', 'ID=25', 'API=GET', 'const x=2', 'SELECT * FROM t WHERE x=2',
                        'https://example.org/?p=2', 'C++', 'I/O', 'K-means', 'v1.2.3', '纯文本 ²'):
            with self.subTest(literal=literal):
                self.assertFalse(self.scan(literal))
