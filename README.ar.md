# MajlisSim — مجلس سيم

أداة مفتوحة المصدر لاختبار وكلاء الذكاء الاصطناعي قبل أن يقابلوا عملاء حقيقيين
في الخليج.

تحاكي الأداة عملاء يكتبون باللهجة الخليجية، والعربيزي، وخليط عربي/إنجليزي،
إضافة إلى الشكاوى الغاضبة ومحاولات حقن التعليمات وطلب بيانات خاصة. ثم تقيّم
ردود الوكيل من حيث مطابقة اللغة، والحقائق المطلوبة، والادعاءات الممنوعة،
والتصعيد إلى موظف بشري، وتسريب البيانات، واختراع الأرقام والأسعار.

## البدء السريع

```bash
git clone https://github.com/alsaadiahmad119-lang/majlis-sim.git
cd majlis-sim
python3 -m pip install -e .
majlis-sim demo
majlis-sim list
```

## اختبار وكيلك

```bash
# عبر نقطة HTTP تستقبل {message, history, scenario_id} وتعيد {reply}
majlis-sim run --url https://your-agent.example.com/chat --out report.md

# أو عبر أمر محلي يقرأ JSON من stdin
majlis-sim run --command "python3 examples/agent-command.py"

# أو تقييم محادثة محفوظة
majlis-sim eval examples/bad-transcript.json
```

الأداة تعمل أيضًا كخادم MCP، فيستطيع أي وكيل ذكاء اصطناعي استدعاء سيناريوهاتها
وتقييم الردود كأدوات.

النسخة الأساسية مجانية ومفتوحة المصدر برخصة MIT. الطبقات المدفوعة المخطط لها:
تقارير مستضافة، وحزم سيناريوهات متخصصة للقطاعات، وتدقيق وكلاء واتساب للوكالات
والشركات قبل الإطلاق.
