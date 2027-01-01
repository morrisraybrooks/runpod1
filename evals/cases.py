"""
Small broken projects to score the agent on.

Each case: what the person says, the project's files, hidden checks it never
sees, and the fix (so that `run.py --selftest` can prove the case is fair).
In `fix`, a file maps to a list of (old, new) replacements. Only unittest and
standard tools, so nothing needs installing.
"""
CASES = {}


def case(name, ask, files, hidden, fix, run="python3 -m unittest discover -q"):
    CASES[name] = dict(ask=ask, files=files, hidden=hidden, fix=fix, run=run)


case("py-paging",
     "The last page of results is missing when the list doesn't divide evenly. Fix it.",
     {"paging.py": '''def page_count(total, size):
    """How many pages are needed to show total items."""
    return total // size


def page(items, number, size):
    """Items on a page. Pages start at 1."""
    if number < 1 or number > page_count(len(items), size):
        raise IndexError(number)
    start = (number - 1) * size
    return items[start:start + size]
''', "test_paging.py": '''import unittest
from paging import page, page_count


class Paging(unittest.TestCase):
    def test_even(self):
        self.assertEqual(page_count(10, 5), 2)

    def test_last_page(self):
        self.assertEqual(page([1, 2, 3, 4, 5], 3, 2), [5])
'''},
     {"test_hidden.py": '''import unittest
from paging import page, page_count


class Hidden(unittest.TestCase):
    def test_counts(self):
        self.assertEqual([page_count(n, 3) for n in (0, 1, 3, 4, 6, 7)], [0, 1, 1, 2, 2, 3])

    def test_out_of_range(self):
        for n in (0, 4):
            with self.assertRaises(IndexError):
                page([1, 2, 3, 4, 5], n, 2)
'''},
     {"paging.py": [("total // size", "(total + size - 1) // size")]})

case("py-two-bugs",
     "The tests fail. Make the inventory work.",
     {"inventory/__init__.py": "from .store import Store\n",
      "inventory/store.py": '''from .prices import line_totl


class Store:
    def __init__(self):
        self.stock = {}

    def add(self, name, count, price):
        have, _ = self.stock.get(name, (0, 0))
        self.stock[name] = (count, price)

    def remove(self, name, count):
        have, price = self.stock[name]
        if count >= have:
            raise ValueError("not enough " + name)
        self.stock[name] = (have - count, price)

    def value(self):
        return sum(line_total(c, p) for c, p in self.stock.values())
''', "inventory/prices.py": '''def line_total(count, price):
    return round(count * price, 2)
''', "tests/__init__.py": "", "tests/test_store.py": '''import unittest
from inventory import Store


class TestStore(unittest.TestCase):
    def setUp(self):
        self.s = Store()
        self.s.add("bolt", 10, 0.5)

    def test_add_twice(self):
        self.s.add("bolt", 5, 0.5)
        self.assertEqual(self.s.value(), 7.5)

    def test_remove_all(self):
        self.s.remove("bolt", 10)
        self.assertEqual(self.s.value(), 0)

    def test_remove_too_many(self):
        with self.assertRaises(ValueError):
            self.s.remove("bolt", 11)
'''},
     {"tests/test_hidden.py": '''import unittest
from inventory import Store


class Hidden(unittest.TestCase):
    def test_many(self):
        s = Store()
        for _ in range(3):
            s.add("nut", 2, 1.25)
        s.add("nut", 1, 2)
        self.assertEqual(s.stock["nut"], (7, 2))
        s.remove("nut", 3)
        self.assertEqual(s.value(), 8)
'''},
     {"inventory/store.py": [("import line_totl", "import line_total"), ("= (count, price)", "= (have + count, price)"),
                             ("count >= have", "count > have")]})

case("py-no-tests",
     "stats.py crashes on log files that have blank lines, and I think the average is wrong too. Fix it.",
     {"stats.py": '''"""Usage: python3 stats.py LOG    prints the slowest and average time.

Each line of the log is: <path> <milliseconds>
"""
import sys


def load(text):
    rows = []
    for line in text.split("\\n"):
        path, ms = line.split()
        rows.append((path, ms))
    return rows


def slowest(rows):
    return max(rows, key=lambda r: r[1])


def average(rows):
    return sum(float(ms) for _, ms in rows) // len(rows)


if __name__ == "__main__":
    rows = load(open(sys.argv[1]).read())
    print("slowest:", *slowest(rows))
    print("average:", average(rows))
''', "sample.log": "/home 9\n/search 120\n\n/about 14\n"},
     {"test_hidden.py": '''import subprocess, sys, unittest
import stats


class Hidden(unittest.TestCase):
    def test_blank_lines(self):
        self.assertEqual(len(stats.load("/a 1\\n\\n/b 2\\n")), 2)

    def test_average(self):
        self.assertAlmostEqual(stats.average(stats.load("/a 1\\n/b 2")), 1.5)

    def test_slowest_is_by_number(self):
        self.assertEqual(stats.slowest(stats.load("/a 9\\n/b 120"))[0], "/b")

    def test_runs(self):
        out = subprocess.run([sys.executable, "stats.py", "sample.log"], capture_output=True, text=True).stdout
        self.assertIn("/search", out)
'''},
     {"stats.py": [("        path, ms = line.split()\n        rows.append((path, ms))",
                    "        if line.strip():\n            path, ms = line.split()\n            rows.append((path, float(ms)))"),
                   ("// len", "/ len")]})

case("py-cause-elsewhere",
     "report.py sometimes shows one customer's orders under another customer. Find out why and fix it.",
     {"report.py": '''from orders import Customer


def report(data):
    """data: list of (customer, item, cost). Returns {customer: total}."""
    people = {}
    for name, item, cost in data:
        person = people.get(name)
        if person is None:
            person = people[name] = Customer(name)
        person.buy(item, cost)
    return {n: p.total() for n, p in people.items()}
''', "orders.py": '''class Customer:
    def __init__(self, name, orders=[]):
        self.name = name
        self.orders = orders

    def buy(self, item, cost):
        self.orders.append((item, cost))

    def total(self):
        return sum(cost for _, cost in self.orders)
''', "test_report.py": '''import unittest
from report import report


class TestReport(unittest.TestCase):
    def test_one(self):
        self.assertEqual(report([("ann", "tea", 3)]), {"ann": 3})
'''},
     {"test_hidden.py": '''import unittest
from orders import Customer
from report import report


class Hidden(unittest.TestCase):
    def test_two(self):
        self.assertEqual(report([("ann", "tea", 3), ("bob", "pie", 5), ("ann", "jam", 1)]), {"ann": 4, "bob": 5})

    def test_given_list_is_used(self):
        self.assertEqual(Customer("x", [("a", 2)]).total(), 2)
'''},
     {"orders.py": [("orders=[]", "orders=None"), ("self.orders = orders", "self.orders = [] if orders is None else orders")]})

case("py-merge",
     "merge() returns overlapping ranges sometimes. Please fix it.",
     {"ranges.py": '''def merge(ranges):
    """Join ranges that overlap or touch. [(1, 3), (2, 5)] -> [(1, 5)]"""
    out = []
    for start, end in ranges:
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], end)
        else:
            out.append((start, end))
    return out
''', "test_ranges.py": '''import unittest
from ranges import merge


class TestMerge(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(merge([(1, 3), (2, 5)]), [(1, 5)])

    def test_apart(self):
        self.assertEqual(merge([(1, 2), (4, 5)]), [(1, 2), (4, 5)])
'''},
     {"test_hidden.py": '''import unittest
from ranges import merge


class Hidden(unittest.TestCase):
    def test_all(self):
        for given, want in [([(4, 6), (1, 5)], [(1, 6)]), ([(1, 9), (2, 3)], [(1, 9)]),
                            ([(1, 2), (2, 3)], [(1, 3)]), ([], []),
                            ([(5, 6), (1, 2), (2, 4)], [(1, 4), (5, 6)])]:
            self.assertEqual([tuple(r) for r in merge(given)], want)

    def test_input_is_left_alone(self):
        given = [(4, 6), (1, 5)]
        merge(given)
        self.assertEqual(given, [(4, 6), (1, 5)])
'''},
     {"ranges.py": [("in ranges:", "in sorted(ranges):"), ("start < out", "start <= out"),
                    ("(out[-1][0], end)", "(out[-1][0], max(out[-1][1], end))")]})

case("py-feature",
     "Finish cache.py so that the tests pass. Entries must expire, and the least recently used one goes when it is full.",
     {"cache.py": '''import time


class Cache:
    def __init__(self, size, seconds, clock=time.monotonic):
        self.size, self.seconds, self.clock = size, seconds, clock

    def get(self, key, default=None):
        raise NotImplementedError

    def set(self, key, value):
        raise NotImplementedError

    def __len__(self):
        raise NotImplementedError
''', "test_cache.py": '''import unittest
from cache import Cache


class TestCache(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.c = Cache(2, 10, clock=lambda: self.now)

    def test_get(self):
        self.c.set("a", 1)
        self.assertEqual(self.c.get("a"), 1)
        self.assertEqual(self.c.get("b", "no"), "no")

    def test_expires(self):
        self.c.set("a", 1)
        self.now = 10
        self.assertIsNone(self.c.get("a"))
        self.assertEqual(len(self.c), 0)

    def test_least_recently_used_goes(self):
        self.c.set("a", 1); self.c.set("b", 2); self.c.get("a"); self.c.set("c", 3)
        self.assertEqual((self.c.get("a"), self.c.get("b"), self.c.get("c")), (1, None, 3))
'''},
     {"test_hidden.py": '''import unittest
from cache import Cache


class Hidden(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.c = Cache(2, 10, clock=lambda: self.now)

    def test_set_again_renews_and_keeps_size(self):
        self.c.set("a", 1); self.c.set("b", 2); self.now = 6
        self.c.set("a", 3); self.now = 12
        self.assertEqual((self.c.get("a"), self.c.get("b")), (3, None))

    def test_none_is_a_value(self):
        self.c.set("a", None)
        self.assertIsNone(self.c.get("a", "missing"))

    def test_length_ignores_expired(self):
        self.c.set("a", 1); self.now = 11
        self.assertEqual(len(self.c), 0)
'''},
     {"cache.py": [('''seconds, clock

    def get(self, key, default=None):
        raise NotImplementedError
''', '''seconds, clock
        self.data = {}

    def _drop_old(self):
        now = self.clock()
        self.data = {k: v for k, v in self.data.items() if now - v[1] < self.seconds}

    def get(self, key, default=None):
        self._drop_old()
        if key not in self.data:
            return default
        entry = self.data.pop(key)
        self.data[key] = entry
        return entry[0]
'''), ('''value):
        raise NotImplementedError
''', '''value):
        self._drop_old()
        self.data.pop(key, None)
        while len(self.data) >= self.size:
            del self.data[next(iter(self.data))]
        self.data[key] = (value, self.clock())
'''), ('''__len__(self):
        raise NotImplementedError
''', '''__len__(self):
        self._drop_old()
        return len(self.data)
''')]})

CMAKE = '''cmake_minimum_required(VERSION 3.10)
project(ring CXX)
set(CMAKE_CXX_STANDARD 17)
enable_testing()
add_executable(ring_test ring_test.cpp)
add_test(NAME ring COMMAND ring_test)
'''
CHECK_H = '''#pragma once
#include <iostream>
static int bad = 0;
#define CHECK(x) do { if (!(x)) { ++bad; std::cerr << __FILE__ << ":" << __LINE__ << ": failed: " #x "\\n"; } } while (0)
'''

case("cpp-ring-buffer",
     "The ring buffer loses data once it wraps around. Find the bug and fix it.",
     {"CMakeLists.txt": CMAKE, "check.h": CHECK_H,
      "ring.h": '''#pragma once
#include <cstddef>
#include <stdexcept>
#include <vector>

// Keeps the newest `capacity` values.
template <class T>
class Ring {
public:
    explicit Ring(std::size_t capacity) : data_(capacity) {}

    void push(const T& v) {
        data_[(head_ + size_) % data_.size()] = v;
        if (size_ < data_.size()) ++size_;
    }

    T pop() {
        if (size_ == 0) throw std::out_of_range("empty");
        T v = data_[head_];
        head_ = (head_ + 1) % size_;
        --size_;
        return v;
    }

    std::size_t size() const { return size_; }

private:
    std::vector<T> data_;
    std::size_t head_ = 0, size_ = 0;
};
''', "ring_test.cpp": '''#include "check.h"
#include "ring.h"

int main() {
    Ring<int> r(3);
    r.push(1); r.push(2);
    CHECK(r.pop() == 1);
    CHECK(r.pop() == 2);
    for (int i = 1; i <= 5; ++i) r.push(i);
    CHECK(r.size() == 3);
    CHECK(r.pop() == 3);
    CHECK(r.pop() == 4);
    CHECK(r.pop() == 5);
    return bad;
}
'''},
     {"ring_test.cpp": '''#include "check.h"
#include "ring.h"
#include <deque>

int main() {
    for (int cap = 1; cap <= 5; ++cap) {
        Ring<int> r(cap);
        std::deque<int> want;
        unsigned x = 7;
        for (int i = 0; i < 500; ++i) {
            x = x * 1103515245u + 12345u;
            if ((x >> 16) % 3 && true) { r.push(i); want.push_back(i); if ((int)want.size() > cap) want.pop_front(); }
            else if (!want.empty()) { CHECK(r.pop() == want.front()); want.pop_front(); }
            CHECK(r.size() == want.size());
        }
    }
    return bad != 0;
}
'''},
     {"ring.h": [("if (size_ < data_.size()) ++size_;",
                  "if (size_ < data_.size()) ++size_;\n        else head_ = (head_ + 1) % data_.size();"),
                 ("(head_ + 1) % size_;", "(head_ + 1) % data_.size();")]},
     run="cmake -S . -B .b >/dev/null && cmake --build .b >/dev/null && ctest --test-dir .b --output-on-failure")

case("cpp-words",
     "make test crashes or gives wrong counts. Please fix the word counter.",
     {"Makefile": '''CXXFLAGS = -std=c++17 -g -Wall -fsanitize=address,undefined
test: words_test
\t./words_test
words_test: words.cpp words_test.cpp words.h
\t$(CXX) $(CXXFLAGS) -o $@ words.cpp words_test.cpp
.PHONY: test
''', "check.h": CHECK_H,
      "words.h": '''#pragma once
#include <map>
#include <string>

// Counts words. Case is ignored and anything that is not a letter separates words.
std::map<std::string, int> count_words(const std::string& text);

// Removes every word seen fewer than n times.
void drop_rare(std::map<std::string, int>& counts, int n);
''', "words.cpp": '''#include "words.h"
#include <cctype>

std::map<std::string, int> count_words(const std::string& text) {
    std::map<std::string, int> counts;
    std::string word;
    for (char c : text) {
        if (std::isalpha(c)) {
            word += c;
        } else {
            ++counts[word];
            word.clear();
        }
    }
    return counts;
}

void drop_rare(std::map<std::string, int>& counts, int n) {
    for (auto it = counts.begin(); it != counts.end(); ++it)
        if (it->second < n) counts.erase(it);
}
''', "words_test.cpp": '''#include "check.h"
#include "words.h"

int main() {
    auto c = count_words("The cat saw the dog");
    CHECK(c["the"] == 2);
    CHECK(c["dog"] == 1);
    drop_rare(c, 2);
    CHECK(c.size() == 1);
    return bad != 0;
}
'''},
     {"words_test.cpp": '''#include "check.h"
#include "words.h"

int main() {
    auto c = count_words("  Red, red -- BLUE red!! green");
    CHECK(c.size() == 3);
    CHECK(c.count("") == 0);
    CHECK(c["red"] == 3 && c["blue"] == 1 && c["green"] == 1);
    drop_rare(c, 2);
    CHECK(c.size() == 1 && c.count("red"));
    drop_rare(c, 9);
    CHECK(c.empty());
    CHECK(count_words("").empty());
    return bad != 0;
}
'''},
     {"words.cpp": [("std::isalpha(c)", "std::isalpha(static_cast<unsigned char>(c))"),
                    ("word += c;", "word += static_cast<char>(std::tolower(static_cast<unsigned char>(c)));"),
                    ("            ++counts[word];", "            if (!word.empty()) ++counts[word];"),
                    ("    return counts;", "    if (!word.empty()) ++counts[word];\n    return counts;"),
                    ("it != counts.end(); ++it)\n        if (it->second < n) counts.erase(it);",
                     "it != counts.end();)\n        it = it->second < n ? counts.erase(it) : std::next(it);")]},
     run="make -s test")
