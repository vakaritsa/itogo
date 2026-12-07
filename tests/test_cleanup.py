from transcriber.cleanup import clean_segments, drop_echo
from transcriber.transcribe import Segment, Word


def test_known_hallucination_phrase_dropped():
    segs = [Segment(0.0, 2.0, "Продолжение следует..."),
            Segment(3.0, 5.0, "Субтитры сделал DimaTorzok"),
            Segment(6.0, 8.0, "Давайте обсудим сроки.")]
    assert [s.text for s in clean_segments(segs)] == ["Давайте обсудим сроки."]


def test_hallucination_tail_stripped_from_real_text():
    seg = Segment(0.0, 9.0, "Выгрузи, пожалуйста, цифры и так далее. Продолжение следует...",
                  words=[Word(0.0, 1.0, "Выгрузи"), Word(1.0, 2.0, "пожалуйста"),
                         Word(2.0, 3.0, "цифры"), Word(3.0, 3.5, "и"),
                         Word(3.5, 4.0, "так"), Word(4.0, 5.0, "далее"),
                         Word(7.0, 8.0, "Продолжение"), Word(8.0, 9.0, "следует")])
    out = clean_segments([seg])
    assert out[0].text == "Выгрузи, пожалуйста, цифры и так далее."
    assert [w.text for w in out[0].words][-1] == "далее"
    assert out[0].end == 5.0


def test_silence_by_model_confidence_dropped():
    silent = Segment(0.0, 2.0, "Спасибо.", no_speech_prob=0.8, avg_logprob=-1.2)
    real = Segment(2.0, 4.0, "Спасибо.", no_speech_prob=0.05, avg_logprob=-0.2)
    assert clean_segments([silent, real]) == [real]


def test_lone_thanks_with_doubtful_confidence_dropped():
    doubtful = Segment(0.0, 1.0, "Спасибо.", no_speech_prob=0.4, avg_logprob=-0.5)
    assert clean_segments([doubtful]) == []


def test_looping_text_dropped():
    loop = Segment(0.0, 30.0, "да да да " * 30, compression_ratio=3.5)
    assert clean_segments([loop]) == []


def test_mic_echo_of_system_audio_removed():
    sys_ = [Segment(10.0, 15.0, "Добрый день, Анна. Проект идёт по плану.")]
    mic = [Segment(10.3, 15.2, "Добрый день, Анна, проект идет по плану"),
           Segment(20.0, 22.0, "Отлично, тогда обсудим сроки.")]
    kept = drop_echo(mic, sys_)
    assert [s.text for s in kept] == ["Отлично, тогда обсудим сроки."]


def test_own_speech_not_mistaken_for_echo():
    sys_ = [Segment(10.0, 15.0, "Проект идёт по плану.")]
    mic = [Segment(11.0, 14.0, "А что со сроками поставки на АБК?")]
    assert drop_echo(mic, sys_) == mic


def test_same_words_far_apart_in_time_not_echo():
    sys_ = [Segment(10.0, 12.0, "Проект идёт по плану.")]
    mic = [Segment(60.0, 62.0, "Проект идёт по плану.")]
    assert drop_echo(mic, sys_) == mic


def test_punctuation_only_segment_dropped():
    assert clean_segments([Segment(0.0, 25.0, "...")]) == []
