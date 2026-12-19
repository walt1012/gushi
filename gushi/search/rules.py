"""Shared eligibility rules for public news search."""

import re

LOCAL = re.compile(r"固始")
NOISE = re.compile(
    r"报废车回收|上门修车|汽车送油|代开发票|加微[信号]|代金券|县长办公会|主持召开|理论学习|县委常委会|动员部署会|政府采购意向|人民政府门户网站"
)
MIN_PARAGRAPH_LEN = 14
