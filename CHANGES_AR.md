# قائمة الملفات المعدلة والمضافة — V13.5 (التحويل الكامل إلى Supabase PostgreSQL)

## الملفات الجديدة (أُنشئت في هذه النسخة)

| الملف | الوظيفة |
|---|---|
| `lamhah_pg.py` | طبقة PostgreSQL الحقيقية: ConnectionPool (psycopg3)، ترجمة لهجة SQLite→PostgreSQL، دلالات معاملات مطابقة لـ sqlite3، `lastrowid` عبر RETURNING، صفوف هجينة (اسم/رقم العمود)، تحويل أخطاء psycopg إلى أنواع sqlite3، retry للانقطاعات العابرة، قفل النسخة الواحدة، ضمان حساب الإدارة، فحص المخطط |
| `sql/01_schema.sql` | مخطط PostgreSQL الكامل المولد من مخطط التطبيق الفعلي: 54 جدولاً + 14 مفتاحاً خارجياً DEFERRABLE + 25 فهرساً معاد بناؤها + سجل ترحيلات — Idempotent بالكامل |
| `sql/02_defaults.sql` | القيم الافتراضية (إعدادات الأكاديمية + وسائل الدفع) — ON CONFLICT DO NOTHING، لا بيانات وهمية |
| `scripts/pg_provision.py` | تهيئة القاعدة (Idempotent) + ضمان صف الإدارة + تحقق نهائي |
| `scripts/pg_check.py` | فحص ما قبل الإقلاع: اتصال/مخطط/ترحيلات/إدارة، رموز خطأ مرقمة، بلا أسرار |
| `scripts/backup_postgres.py` | نسخ احتياطي تشغيلي (pg_dump إن توفر وإلا JSON لقطة) + سياسة آخر 14 نسخة |
| `scripts/run_functional_tests.py` | الاختبار الوظيفي الشامل: 20 مجموعة / 72 فحصاً على القاعدة الفعلية مع تنظيف ذاتي |
| `tests/test_lamhah_pg.py` | اختبارات وحدة للترجمة والصفوف الهجينة (بلا قاعدة بيانات) |
| `ENVIRONMENT_VARIABLES_AR.md` | دليل متغيرات البيئة الكامل |
| `TEST_REPORT_AR.md` | تقرير الاختبارات بالنتائج الفعلية |
| `CHANGES_AR.md` | هذا الملف |
| `tests/functional_results_last_run.txt` | المخرجات الخام لأخر تشغيل للاختبار الوظيفي |

## الملفات المعدلة

| الملف | التعديلات |
|---|---|
| `lamhah_academy.py` | (1) الاستيراد من `lamhah_pg` بدل جسر V13 التجريبي. (2) الإصدار `13.5.0`. (3) `backup_db`: نسخة JSON لقطة كاملة في وضع PG بدل الرفض. (4) `backup_integrity`: فحص نسخ JSON. (5) `restore_db`: استعادة ذرّية داخل معاملة واحدة مع نسخة أمان. (6) إصلاح استعلام ترتيب الاختبار (`GROUP BY a.id, s.full_name`). (7) إصلاح تقرير أعلى الدورات (`GROUP BY c.id, c.title`). (8) `_validate_persistent_runtime_storage`: فرع PG عبر `validate_schema()` + `ensure_admin_account()`. (9) `main()`: قفل النسخة الواحدة + تحريره عند الخروج + تسجيل معلومات الاتصال الآمنة |
| `infrlo_start.sh` | إعادة كتابة كاملة: نقطة دخول PostgreSQL — فحص صيغة DSN، توفر psycopg/psycopg_pool، ثم `pg_check.py` ثم تشغيل البوت؛ لا يعتمد أي ملف SQLite |
| `requirements.txt` | إضافة `psycopg[binary]>=3.2,<4` و`psycopg-pool>=3.2,<4` |
| `.env.example` | جديد: نموذج المتغيرات مع شرح كل متغير |
| `README_AR.md` | إعادة كتابة كاملة للنسخة الجديدة |
| `tests/test_persistent_storage_entrypoint.py` | إعادة كتابة لعقد نقطة الدخول الجديد (رفض غياب BOT_TOKEN/DATABASE_URL، رفض روابط غير PostgreSQL، فشل نظيف بلا أسرار) |

## الملفات المحذوفة (من نسخة V13)

| الملف | السبب |
|---|---|
| `lamhah_postgres_compat.py` | استُبدلت بـ `lamhah_pg.py` — الجسر التجريبي كان يكسر المعاملات (`autocommit` مع `BEGIN` يدوي) ويتجاهل `row_factory` وبلا pool ولا retry |
| `scripts/provision_fresh_supabase.sh` | استُبدل بـ `scripts/pg_provision.py` (يعمل بدون بناء SQLite محلياً) |
| `infrlo_start_v13.sh` | توحيد نقطة الدخول في `infrlo_start.sh` |
| `POSTGRESQL_PHASE1_REPORT_AR.md`، `POSTGRESQL_V13_STATUS_AR.md`، `POSTGRESQL_V13_DEPLOYMENT_AR.md`، `POSTGRESQL_MIGRATION_GUIDE_AR.md`، `REPORT_AR.md` | وثائق مرحلية قديمة استُبدلت بـ README/TEST_REPORT/ENV/CHANGES المحدثة |
| `tests/test_postgres_compat.py`، `tests/test_postgres_migration_foundation.py` | كانت تختبر الجسر المحذوف |

## الملفات غير المعدلة (كما هي من V12.8.1/V13)

- `lamhah_v12_migrations.py` — ترحيلات SQLite للتطوير المحلي فقط (تُتخطى في وضع PG).
- `initialize_v12_db.py` — أداة بناء قاعدة SQLite جديدة للتطوير المحلي.
- `scripts/migrate_sqlite_to_postgres.py` — أداة ترحيل بيانات SQLite قائمة (بقيت كما هي، مطابقة لمخططنا).
- `run_v12.sh`، `stop_v12.sh`، `start_supervisor.sh`، `scripts/termux_update_source.sh`، `scripts/verify_and_activate_infrlo.sh` — أدوات قديمة/مساعدة لم تُمس.
- `fonts/`، `assets/`، `.gitignore` — بدون تغيير.

## إحصائية التعديل على الملف الرئيسي

- عدد الأسطر المعدلة في `lamhah_academy.py`: ≈270 سطراً (213 إضافة + 58 حذفاً) من أصل ~12,900 —
  أي أن أكثر من 98% من كود الوظائف لم يُمس، حفاظاً على سلوك البوت وترتيب أزراره.
