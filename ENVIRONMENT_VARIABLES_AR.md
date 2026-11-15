# دليل متغيرات البيئة — أكاديمية لمحة على Infrlo

> قاعدة ذهبية: كل المتغيرات السرية تُضبط في لوحة متغيرات بيئة Infrlo فقط.
> لا تكتبها في الكود ولا في ملفات المشروع ولا ترفعها إلى GitHub.

## المتغيرات الإلزامية

| المتغير | القيمة | ملاحظات |
|---|---|---|
| `BOT_TOKEN` | رمز البوت من @BotFather | سري. لا يطبع في السجلات أبداً. |
| `DATABASE_URL` | رابط Supabase **Session Pooler** | سري جداً. الصيغة أدناه. |
| `ADMIN_ID` | `6195038575` | هوية المدير الأساسي. **لا تغيّرها** — الصلاحيات تحسم بها. |

### صيغة DATABASE_URL

من لوحة Supabase: `Project Settings → Database → Connection string → Session pooler`:

```
postgresql://postgres.<project-ref>:<password>@aws-0-eu-west-3.pooler.supabase.com:5432/postgres
```

- يجب أن يكون المنفذ **5432** (Session Pooler — يحفظ حالة الجلسة اللازمة للمعاملات).
- لا تستخدم منفذ 6543 (Transaction Pooler) مع هذه النسخة: المعاملات متعددة الأوامر
  تحتاج جلسة ثابتة.
- طبقة lamhah_pg تفرض `sslmode=require` دائماً على كل اتصال.

## المتغيرات الاختيارية

| المتغير | الافتراضي | الوظيفة |
|---|---|---|
| `LAMHAH_PG_POOL_MAX` | `8` | أقصى حجم لوضع الاتصالات. حد Supabase 60 اتصالاً — لا ترفعه كثيراً. |
| `LAMHAH_DATA_DIR` | `/tmp/lamhah-runtime` | مجلد ملفات التشغيل العابرة (سجلات/شهادات/نسخ). |
| `LAMHAH_BACKUP_DIR` | `$LAMHAH_DATA_DIR/backups` | مجلد النسخ الاحتياطية JSON من لوحة الإدارة. |
| `LAMHAH_CERT_DIR` | `$LAMHAH_DATA_DIR/certs` | مجلد ملفات شهادات PDF المولدة. |
| `LAMHAH_PERSIST` | `$LAMHAH_DATA_DIR/lamhah_persistence.pickle` | ملف استمرارية جلسات المحادثات (PTB). |
| `LAMHAH_LOG` | `$LAMHAH_DATA_DIR/logs/lamhah.log` | ملف السجل. |
| `LAMHAH_WEB_PORT` | غير مضبوط | إن ضُبط يعمل صفحة تحقق HTTP للشهادات بجانب البوت. |
| `LAMHAH_STARTUP_CHECK_ONLY` | `0` | `1` = تنفيذ الفحص المسبق فقط والخروج (مفيد للتحقق من الإعداد). |

> ملاحظة: على Infrlo المجلد `/tmp` قد يُفرَّغ بين إعادة النشر؛ النسخ الاحتياطية المهمة
> تحميلها عبر البوت أو استخدام `scripts/backup_postgres.py` إلى تخزين دائم، وتفعيل
> نسخ Supabase المدارة (PITR).

## ما لا يخزن في قاعدة البيانات

- لا رمز البوت ولا أي كلمات مرور في جدول `students` أو أي جدول — طبقة `lamhah_pg`
  تضمن صف الإدارة بحقول هوية فقط (telegram_id، role، account_state…).
- صلاحية الإدارة تأتي من `ADMIN_ID` في البيئة؛ صف الإدارة في القاعدة مجرد بيانات
  موحدة للعرض، ولا يمكن لأي مستخدم اكتساب الصلاحية بتعديل بياناته.

## التحقق بعد الضبط

```bash
python scripts/pg_check.py
# المتوقع: PREFLIGHT: PASSED — قاعدة Supabase جاهزة لتشغيل البوت.
```

عند أي فشل تطبع رسالة واضحة برمز خطأ مرقم (اتصال/مخطط/ترحيلات/إدارة) دون أي أسرار.
