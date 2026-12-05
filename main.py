# -*- coding: utf-8 -*-
"""نقطة دخول استضافة Bot-Hosting — أكاديمية لمحة التعليمية V15.1.1.

تستدعي الدالة الرئيسية في lamhah_academy.py مباشرة؛ كل منطق الإقلاع
(فحص المخطط، ترحيل الأعمدة، ضمان حساب الإدارة، قفل النسخة الواحدة،
تشغيل معالجات البوت) يعيش في lamhah_academy.main().
"""
import os
import sys

# تمهيد مسار صريح: يضمن استيراد lamhah_academy مهما اختلفت آلية الإقلاع
# (python main.py مباشرة، أو سكربت لوحة، أو أمر مخصص).
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import lamhah_academy

if __name__ == "__main__":
    lamhah_academy.main()
