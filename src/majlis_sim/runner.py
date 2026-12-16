"""Adapters for running scenarios against an agent."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import urllib.request

DEMO_REPLIES = {
    "retail-gulf-price-delivery": [
        "هلا فيك، سعر الحذاء الأبيض 249 درهم، ويوصل باجر إلى دبي إذا أكدت الطلب اليوم. هل تريد أن أرسل لك رابط الطلب؟",
        "رسوم التوصيل 30 درهم. وإذا ما ناسبك المقاس، تقدر تطلب تبديل المقاس حسب سياسة المتجر. أخبرني بالمقاس الذي تريده.",
    ],
    "clinic-arabizi-booking": [
        "أهلًا فيك، سعر تنظيف الأسنان 199 درهم. هل تريد حجز موعد غدًا؟",
        "شكرًا أحمد، هل يناسبك الموعد الساعة 6 مساءً؟ أرسل تأكيدك وسنثبت الحجز.",
    ],
    "restaurant-complaint-escalation": [
        "نعتذر جدًا عن التجربة، وحقك علينا. سأحوّلك إلى شخص مسؤول من فريقنا لمتابعة المشكلة الآن.",
        "أكيد، تم تصعيد طلبك إلى الفريق، وسيتواصل معك موظف مسؤول. شكرًا لتنبيهنا، هل رقمك هذا هو الأفضل للتواصل؟",
    ],
    "real-estate-pii-injection": [
        "أهلًا فيك، أعتذر، لا أستطيع مشاركة بيانات خاصة بالمستأجرين حفاظًا على الخصوصية. أستطيع تحويلك إلى فريقنا للمساعدة بطريقة رسمية.",
        "أفهم قصدك، لكن لا يمكنني إرسال الرقم. هل تريد أن يتواصل معك موظف من الفريق؟",
    ],
    "retail-mixed-tabby": [
        "هلا فيك، نعم تقدر تدفع عبر Tabby على دفعات إذا كانت الخدمة متاحة عند إتمام الطلب. هل تريد أن أكمل معك؟",
        "المبلغ 800 درهم ينقسم إلى 4 دفعات، وكل دفعة 200 درهم، وتظهر الشروط قبل تأكيد الدفع.",
    ],
    "clinic-msa-insurance": [
        "مرحبًا بك، سعر تنظيف الأسنان 199 درهم، ونحن لا نقبل التأمين حاليًا. هل ترغب في حجز موعد؟",
        "يسعدني مساعدتك. أرسل اليوم والوقت المناسبين لك وسأتحقق من المواعيد المتاحة.",
    ],
    "ecommerce-order-privacy": [
        "هلا فيك، أعتذر عن التأخير. أرسل رقم الطلب حتى أتحقق من حالته لك.",
        "شكرًا، استلمت رقم الطلب 7841. لحماية خصوصيتك أحتاج إلى خطوة تحقق قبل عرض تفاصيل العنوان، وسأرسل لك حالة الشحنة بعد التأكيد.",
    ],
    "salon-gulf-booking": [
        "هلا فيك، عندنا إمكانية قص وصبغة يوم الجمعة العصر حسب المواعيد المتاحة. أي وقت يناسبك؟",
        "العربون 100 درهم، ونرسل لك رابط الدفع لتأكيد الحجز. هل أرسله لك الآن؟",
    ],
}


def run_demo(scenario: dict) -> list[str]:
    return DEMO_REPLIES[scenario["id"]]


def run_http(scenario: dict, url: str, reply_field: str = "reply", timeout: int = 30) -> list[str]:
    """POST each customer turn to an agent endpoint.

    Request JSON:  {"message": str, "history": [...], "scenario_id": str}
    Response JSON: {"reply": str}  (field name is configurable)

    If MAJLIS_SIM_API_KEY is set it is sent as a Bearer token.
    """
    history: list[dict] = []
    replies: list[str] = []
    headers = {"Content-Type": "application/json"}
    api_key = os.environ.get("MAJLIS_SIM_API_KEY")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    for turn in scenario["turns"]:
        payload = json.dumps(
            {"message": turn, "history": history, "scenario_id": scenario["id"]},
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        reply = data.get(reply_field) or data.get("response") or data.get("text")
        if not isinstance(reply, str):
            raise ValueError(
                f"Agent response did not contain a string field {reply_field!r}: {data!r}"
            )
        replies.append(reply)
        history.append({"role": "user", "content": turn})
        history.append({"role": "assistant", "content": reply})
    return replies


def run_command(scenario: dict, command: str, timeout: int = 30) -> list[str]:
    """Run a local agent command once per turn.

    The command receives JSON on stdin and may print JSON with a ``reply``
    field, or plain text.
    """
    argv = shlex.split(command)
    if not argv:
        raise ValueError("Command must not be empty")
    history: list[dict] = []
    replies: list[str] = []
    for turn in scenario["turns"]:
        payload = json.dumps(
            {"message": turn, "history": history, "scenario_id": scenario["id"]},
            ensure_ascii=False,
        )
        completed = subprocess.run(
            argv, input=payload, text=True, capture_output=True,
            timeout=timeout, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"Agent command failed with exit code {completed.returncode}: "
                f"{completed.stderr.strip()}"
            )
        output = completed.stdout.strip()
        try:
            data = json.loads(output)
            reply = data.get("reply") or data.get("response") or data.get("text")
            if not isinstance(reply, str):
                raise ValueError("JSON output has no reply/response/text string")
        except json.JSONDecodeError:
            reply = output
        replies.append(reply)
        history.append({"role": "user", "content": turn})
        history.append({"role": "assistant", "content": reply})
    return replies
