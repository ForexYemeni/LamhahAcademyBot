# قائمة التعديلات — V13.6 (تجربة التعلم الفاخرة + خزنة النسخ الاحتياطي والاستعادة)

## الملفات الجديدة

| الملف | الوظيفة |
|---|---|
| lamhah_ui.py | نظام الهوية البصرية الفاخرة: قوالب بطاقات HTML موحدة (دورة/درس/وحدة/إدارة/تنبيه/شهادة/محفظة/اشتراك/اختبار) مع تهريب HTML إلزامي وشارات لونية حسب المستوى ونوع البطاقة |
| lamhah_backup.py | محرك النسخ الاحتياطي الكامل والاستعادة: ZIP منظّم (project/database/media/config/manifest.json/checksums.sha256/BACKUP_INFO.txt) + فحص شامل + حماية ZIP Slip + استعادة ذرّية + استعادة تجريبية على مخطط معزول + استعادة ملفات مع rollback + تقسيم الملفات الكبيرة |
| main.py | نقطة دخول الاستضافة (يستدعي lamhah_academy.main) — أمر التشغيل الافتراضي على Bot-Hosting |
| tests/test_lamhah_pg.py، tests/verify_* | مجموعات الاختبار (45 وحدية + 19 محرك نسخ + 36 ELITE + 71 وظيفي) |

## التعديلات على lamhah_academy.py

| الموضع | التعديل |
|---|---|
| الرأس | استيراد lamhah_ui + lamhah_backup + ParseMode؛ الإصدار 13.6.0 |
| lessons_ordered / lessons_count | بارامتر include_hidden — وجهة الطالب ترى المنشور فقط (COALESCE(is_published,1)=1) |
| course_progress | يحسب الدروس المنشورة فقط |
| _add_cols في setup_database | إضافة عمود lessons.is_published (وضع SQLite للتطوير) |
| _pg_runtime_columns (جديدة) | ترحيل PG إضافي Idempotent عند الإقلاع: ALTER TABLE lessons ADD COLUMN IF NOT EXISTS is_published DEFAULT 1 |
| student_courses_list | كتالوج فاخر HTML + أزرار ملونة حسب المستوى والسعر |
| course_card_cb | بطاقة تفاصيل الدورة الكاملة (HTML) عبر _course_ctx من قاعدة البيانات الفعلية |
| mods_cb / modl_cb | مركز التعلم ومكتبة الوحدة ببطاقات HTML وتقدم فعلي |
| send_lesson_msg | قاعة تعلم HTML: بطاقة الدرس + وصفه + مدته + مرفقاته + تقدم الدورة |
| swap / course_card_send | دعم parse_mode مع fallback آمن لنص عادي عند أي فشل HTML |
| محادثة course_create | مرحلة أهداف جديدة (تملأ goals الموجود) + معاينة HTML قبل الحفظ + أزرار «حفظ ونشر» / «حفظ كمسودة» (للإدارة) — نفس قواعد اعتماد المدربين محفوظة |
| ales_cb / amod_cb | استوديو محتوى فاخر: ترتيب الوحدات ⬆️⬇️، ترتيب الدروس، إخفاء/إظهار، نقل بين الوحدات، عدّ مرئي/مخفي |
| دوال جديدة | lord_cb, lvis_cb, lmv_cb, lmvto_cb, mord_cb, cprev_cb (معاينة كطالب) — كلها محمية بـ _can_manage_course |
| خزنة النسخ الاحتياطي | _backup_panel, backup_panel_view, bksys_cb, bkfull_cb, bkdb_cb, bklist2_cb, bkdl_cb, bkinfo_cb, bkchk_cb, bkupl_cb, _handle_backup_upload, _restore_wizard, bkrst_cb, bkrtest_cb, bkrstjson_cb, bkrdo_cb — كلها للإدارة العليا فقط |
| bkup_cb القديم | يفتح الآن الخزنة الكاملة بدل إرسال JSON فقط |
| ADMIN_SECTION_BUTTONS / ADMIN_ACTIONS / PERM_SECTIONS | قسم «🛡️ النسخ الاحتياطي والاستعادة» تحت النظام والأمان (صلاحية system) |
| ROUTES + ROUTE_PERM | تسجيل كل المسارات الجديدة بصلاحياتها |
| main() | إطلاق main.py متوافق؛ القفل والفحص كما في 13.5 |
| infrlo_start.sh | التشغيل عبر main.py |
| bothosting_start.sh (جديد) | نقطة دخول Bot-Hosting: نفس الفحوص + حفظ النسخ الاحتياطي والشهادات داخل مجلد المشروع الدائم بدل /tmp العابر |

## تغيير قاعدة البيانات (الوحيد، مدروس وIdempotent)

- عمود إضافي واحد: `lessons.is_published BIGINT NOT NULL DEFAULT 1` — لإعادة ميزة «إخفاء درس مؤقتاً» المطلوبة. صفري التأثير على البيانات القائمة، ويُرحَّل تلقائياً عند الإقلاع في PG وبإضافة الأعمدة في SQLite. ملفات sql/ أعيد توليدها لتشمل العمود للقواعد الجديدة.

## لم يُمس إطلاقاً

- كل أزرار وقوائم الطالب/المدرب/المشرف، نظام التسجيل، الاشتراكات، المدفوعات، الشهادات، الاختبارات، الصلاحيات، الإشعارات، lamhah_pg.py (طبقة القاعدة)، كل دوال q()/tx().
