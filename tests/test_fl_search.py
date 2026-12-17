import unittest
from bs4 import BeautifulSoup
from app.fl_search import budget_info, category_url, parse_cards, project_subcategories, SourceError


class PublicListingTests(unittest.TestCase):
    def test_parse_only_orders(self):
        html = """
        <div id="project-item123" data-id="qa-lenta-1">
          <a id="prj_name_123" href="/projects/123/example.html">Example</a>
          <div class="b-post__price">до 10 000 ₽</div>
          <div class="b-post__body">Description</div>
          <div class="b-post__foot"><span class="b-post__bold">Заказ</span></div>
        </div>
        <div id="project-item124" data-id="qa-lenta-1">
          <a id="prj_name_124" href="/projects/124/example.html">Example</a>
          <div class="b-post__foot"><span class="b-post__bold">Вакансия</span></div>
        </div>"""
        cards = parse_cards(BeautifulSoup(html, "html.parser"))
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["budget_type"], "up_to")
        self.assertEqual(cards[0]["budget_max"], 10000)

    def test_source_restrictions(self):
        with self.assertRaises(SourceError):
            category_url("https://example.com/projects/category/test/")
        self.assertEqual(budget_info("по договорённости"), ("unknown", None, None))

    def test_subcategory_requires_project_breadcrumb(self):
        url = "https://www.fl.ru/projects/category/test/sub/"
        html = """
        <nav><a href="/projects/category/test/sub/">Sub</a></nav>
        <div class="col-12 pt-14"><div class="mb-20">
          <div class="text-13"><a href="/projects/category/test/sub/">Sub</a></div>
        </div></div>"""
        soup = BeautifulSoup(html, "html.parser")
        self.assertEqual(project_subcategories(soup, {url: 42}), {42})
        self.assertEqual(project_subcategories(BeautifulSoup(html.split("<div")[0], "html.parser"), {url: 42}), set())
