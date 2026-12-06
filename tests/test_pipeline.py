"""Run with: python -m unittest discover tests"""
import datetime as dt
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_site  # noqa: E402
import fetch  # noqa: E402

LIDL = ('"Населено място","Търговски обект","Наименование на продукта","Код на продукта","Категория","Цена на дребно","Цена в промоция"\r\n'
        '"56784","151 - Пловдив/бул. Освобождение 43","Terter Кисело мляко краве 2,9%","7208993","7","0.46",""\r\n'
        '"56784","151 - Пловдив/бул. Освобождение 43","Прясно сирене Адриатикос","7000001","8","9.00","7.66"\r\n'
        '"68134","195 - София/ул. Княжевска 5","Крем сапун","5568858","83","0.88",""\r\n')
KAUFLAND = ('Населено място,Търговски обект,Наименование на продукта,Код на продукта,Категория,Цена на дребно,Цена в промоция\n'
            '56784,"Кауфланд Пловдив-Тракия,Освобо -  rp.Пловдив,бул. Освобождение 47",Народен Салам 750 гр,00010195,27,5.19,0\n'
            '56784,"Кауфланд Пловдив-Тракия,Освобо -  rp.Пловдив,бул. Освобождение 47",Мляко 1л,00010200,6,"1,99","1,49"\n'
            '56784,"Кауфланд Пловдив-Тракия,Освобо -  rp.Пловдив,бул. Освобождение 47",Мляко 1л,00010200,6,"1,99","1,49"\n')
LEXI_CP1251 = ('Населено място;Търговски обект;Наименование на продукта;Код на продукта;Категория;Цена на дребно;Цена в промоция\n'
               '56784;Супермаркет ЛЕКСИ - Марица;ХЛЯБ;3307;1;1,18;2,00\n').encode("cp1251")


def make_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Лидл България_131071587.csv", "﻿" + LIDL)
        z.writestr("Кауфланд България_131129282.csv", KAUFLAND)
        z.writestr("СУПЕРМАРКЕТИ ЛЕКСИ (Алекс трейд 2010 ЕООД)_200978413.csv", LEXI_CP1251)
        z.writestr("readme.txt", "x")
    return buf.getvalue()


class ExtractTest(unittest.TestCase):
    def test_extract(self):
        rows = fetch.extract(make_zip())
        chains = sorted({r[0] for r in rows})
        self.assertEqual(chains, ["Кауфланд България", "Лидл България", "СУПЕРМАРКЕТИ ЛЕКСИ"])
        self.assertEqual(len(rows), 5)  # Sofia row dropped, Kaufland duplicate dropped
        milk = next(r for r in rows if r[2] == "00010200")
        self.assertEqual((milk[5], milk[6]), ("1.99", "1.49"))
        salami = next(r for r in rows if r[2] == "00010195")
        self.assertEqual(salami[6], "")  # promo 0 -> none
        bread = next(r for r in rows if r[2] == "3307")
        self.assertEqual(bread[6], "")  # promo above regular -> none


class ScoreTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(build_site.label_for(1.0, [1.2] * 3), "new")
        self.assertEqual(build_site.label_for(1.0, [1.2] * 30), "real")
        self.assertEqual(build_site.label_for(1.0, [1.0] * 20 + [1.2] * 10), "usual")
        self.assertEqual(build_site.label_for(1.0, [0.9] * 5 + [1.2] * 25), "fake")

    def test_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            fetch.DAILY = build_site.DAILY = Path(tmp) / "daily"
            fetch.STORES = Path(tmp) / "stores.csv"
            fetch.PRODUCTS = Path(tmp) / "products.csv.gz"
            build_site.OUT = Path(tmp) / "docs"
            start = dt.date(2026, 11, 1)
            for i in range(35):
                day = start + dt.timedelta(days=i)
                last = i == 34
                fetch.save(day, [
                    ["Lidl", "S1", "A", "Butter", "9", "7.89", "5.99" if last else ("4.99" if i == 20 else "")],
                    ["Lidl", "S1", "B", "Milk", "6", "1.99", "1.29" if last else ""],
                ])
            self.assertEqual(build_site.main(), 0)
            html = (build_site.OUT / "index.html").read_text()
            self.assertIn('"label":"fake"', html)
            self.assertIn('"label":"real"', html)


if __name__ == "__main__":
    unittest.main()


class SizeTest(unittest.TestCase):
    def test_sizes(self):
        from sizes import parse_size
        cases = {
            "Препарат за съдове FAIRY Lemon 2x750мл": (1.5, "l"),
            "Бяло саламурено сирене БУЛГАРЧЕ,кг": (1.0, "k"),
            "МЛЯКО КИСЕЛО ТРОЯНСКО ДОМАШНО 3.6 % 500 Г FARM": (0.5, "k"),
            "ЯЙЦА РАЗМЕР M 6 БР БЕЛИ": (6.0, "p"),
            "KimboAromaGold кафе мл.100%Ar.мет.к.250г": (0.25, "k"),
            "Мляко 1,5л": (1.5, "l"),
            "Краве сирене ЗНП": (None, None),
            "Беленско Сирене от краве мляко кофа ~8кг": (1.0, "k"),
            "Елена Краве сирене 8кг": (1.0, "k"),
            "Брашно тип 500 5 кг": (5.0, "k"),
            "Aptamil 4 Адапт.мляко 2г.+Pronutra 800г": (0.8, "k"),
            "ВИНО A GOOD YEAR КАБЕРНЕ 075Л": (0.75, "l"),
            "0.750МЛ Б.ВИНО КАЛИСТА ШАРДОНЕ": (0.75, "l"),
            "Черни маслини Услу,201-260кг": (None, None),
            "~4КГ ПИЛ.БУТ С ГРЪБ ОХЛ.ГАСТРО": (1.0, "k"),
        }
        for name, want in cases.items():
            self.assertEqual(parse_size(name), want, name)


def _row(name, *euros):
    cells = "".join(f'<div><span class="price">{e}</span> <span class="currency">€</span>'
                    f' <span class="price">20%</span> <span class="currency">лв.</span></div>' for e in euros)
    return f'<div class="product"> <div class="actualProduct" style="x"> {name} </div> {cells} </div>'


class BrochureTest(unittest.TestCase):
    def test_parse(self):
        import brochures
        page = "".join([
            _row("Валидност: От четвъртък 03.12. до сряда 09.12.2026 г."),
            _row("Посочените цени са в евро с включен ДДС."),
            _row("Contello Prosecco 1,5 л", "7.99", "5.99"),
            _row("Сега в Billa - Castello Крема сирене 125 г Продукт, маркиран с червена звезда", "1.99"),
            _row("Когато празникът е изискан*"),
            _row("Козе сирене 180 г", "4.99", "3.99"),
            _row("* Офертите са валидни само за магазини BILLA: София, бул. България 55"),
            _row("Друга секция"),
            _row("Мляко 1 л", "1.49", "1.19"),
        ])
        cat = brochures.parse(page, dt.date(2026, 12, 6))
        self.assertEqual((cat["from"], cat["to"]), ("2026-12-03", "2026-12-09"))
        self.assertEqual(cat["items"], [
            {"name": "Contello Prosecco 1,5 л", "price": 5.99, "old": 7.99},
            {"name": "Castello Крема сирене 125 г", "price": 1.99},
            {"name": "Мляко 1 л", "price": 1.19, "old": 1.49},
        ])
