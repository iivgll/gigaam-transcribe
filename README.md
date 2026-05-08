# GigaAM Transcribe

Простое macOS-приложение для транскрипции видео и аудио на русском с разделением спикеров. На базе [GigaAM-v3](https://huggingface.co/ai-sage/GigaAM-v3) (распознавание речи) и [pyannote.audio](https://github.com/pyannote/pyannote-audio) (диаризация).

## Возможности

- Drag-and-drop видео/аудио (mp4, mov, mp3, wav и др.) в окно или на иконку в Dock
- Очередь задач — кидай несколько файлов, обработают по одному
- Реальный прогресс по фазам (% внутри каждой)
- Кнопка отмены текущей задачи
- История транскрипций с быстрым доступом к результатам
- Выход: `.txt` (с таймкодами и спикерами) + `.srt` (субтитры)
- Работает локально, ничего не отправляет в сеть кроме первой загрузки моделей

## Системные требования

- macOS 11+ (Apple Silicon рекомендуется — на M1/M2/M3 работает через MPS)
- Python 3.11 или 3.12
- ffmpeg (`brew install ffmpeg`)
- ~3 ГБ свободно для моделей

## Установка

Одной командой:

```bash
git clone https://github.com/iivgll/gigaam-transcribe.git
cd gigaam-transcribe
./install.sh
```

Скрипт сам поставит Homebrew/ffmpeg/Python если их нет, создаст venv с зависимостями и соберёт `/Applications/GigaAM.app`.

Если планируешь использовать разделение по спикерам — настрой Hugging Face:

1. Создать токен (read): https://huggingface.co/settings/tokens
2. Принять условия (Accept) на двух страницах:
   - https://huggingface.co/pyannote/segmentation-3.0
   - https://huggingface.co/pyannote/speaker-diarization-community-1
3. Добавить в `~/.zshrc`:
   ```bash
   export HF_TOKEN=hf_xxxxxxxxxxxx
   ```
   и перезапустить терминал.

Без токена работает режим «Без разделения» (просто текст с таймкодами) — это дефолт.

## Использование

1. Запусти `GigaAM.app` (или перетащи на иконку любой видеофайл)
2. Укажи число спикеров (`0` = авто) и при желании папку для сохранения
3. Жми «Транскрибировать» (или просто дропай файлы — они уйдут в очередь)
4. По окончании — кнопки «Открыть .txt» и «Показать в Finder»

Результат — рядом с видео или в выбранной папке:
- `<имя>.txt` — текст с таймкодами и спикерами
- `<имя>.srt` — субтитры

Пример вывода:
```
[00:00:04] Speaker 1:
  привет, как дела
  расскажи про проект

[00:02:09] Speaker 2:
  всё хорошо, в целом запустили
```

## Структура проекта

```
gigaam-transcribe/
├── gigaam_core.py    — пайплайн: ffmpeg(amix+speechnorm) → diarize → ASR per turn
├── app.py            — PyQt6 GUI: очередь, отмена, история, drag-drop
├── history.py        — JSON-история в ~/Library/Application Support/GigaAM
├── icon.py           — генератор иконки приложения
├── install.sh        — one-shot установщик (brew, ffmpeg, venv, .app)
├── setup.sh          — только Python-зависимости (если ffmpeg уже есть)
├── build-app.sh      — собирает /Applications/GigaAM.app
└── LICENSE           — MIT
```

## Архитектура транскрипции

```
видео → ffmpeg (amix всех аудио-стримов + speechnorm) → mono 16kHz wav
        → диаризация pyannote → турны [(start, end, speaker), …]
        → GigaAM-v3 ASR на каждом турне отдельно → блоки текста
        → склейка консекутивных блоков одного спикера → .txt + .srt
```

Ключевая фишка — **diarize-then-ASR per turn**: каждый блок текста физически приходит из аудио ровно одного спикера, перепутать атрибуцию невозможно.

## Лицензия

MIT — см. [LICENSE](LICENSE).

Используемые модели и библиотеки имеют свои лицензии:
- GigaAM-v3 — MIT (Salute Developers)
- pyannote.audio — MIT
- Pyannote модели на HF (segmentation-3.0, speaker-diarization-community-1) — некоммерческое использование требует согласия их владельцев на странице модели
