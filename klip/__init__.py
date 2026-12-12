"""Klip kesici paketi: indirme, analiz, seçim ve dikey klip üretimi."""
from . import texts


def _install_text_fallbacks() -> None:
    """Kanca ve kapanış üreticileri hiç boş metin döndürmesin diye sarılır."""
    from . import pipeline

    hook_source = pipeline._hook_text
    closing_source = pipeline._closing_question

    def hook_with_fallback(title, words, spans):
        return texts.ensure_hook(hook_source(title, words, spans))

    def closing_with_fallback(title, words, spans):
        return texts.ensure_closing(closing_source(title, words, spans))

    pipeline._hook_text = hook_with_fallback
    pipeline._closing_question = closing_with_fallback


try:
    _install_text_fallbacks()
except ImportError:  # alt modül henüz yükleniyor; o modül paketi kendisi çağırır
    pass
