# Подготовка к публикации на GitHub

## Карточка репозитория

Имя исходного репозитория — **ai-learning-mentor**.

Краткое описание (EN, для поля About):

> A reusable AI tutor for any subject: adaptive curricula, lessons, practice, mastery checks, and independent course journals and persistent local progress across agents.

Краткое описание (RU):

> Универсальный шаблон AI-наставника для изучения любой дисциплины с несколькими независимыми курсами, персональными программами, практикой и локальной памятью между сессиями.

Topics: `ai-tutor`, `self-learning`, `education`, `agentic-ai`, `agents-md`, `codex`, `claude-code`, `opencode`, `python`, `github-template`.

Лицензия — MIT. В LICENSE сохранено авторство исходного проекта. При распространении и модификации сохраняйте уведомление об авторстве и текст лицензии.

## Перед публикацией

- [ ] Открыта отдельная папка именно Learning Mentor.
- [ ] Не содержатся версии реальных уроков, работы ученика, оценки, сканы, исходный математический курс, приватные пути, токены или информация о принтере. Содержатся только общие инструкции и синтетические примеры.
- [ ] `courses/`, `study/`, `study-*/`, `drafts/`, локальные ключи и кеши исключены из Git. Помните, что .gitignore не исключает уже отслеживаемые файлы — проверяйте будущий коммит.
- [ ] Локальные тесты и проверка примеров проходят.
- [ ] Выбраны владелец GitHub, имя репозитория и видимость; проверена строка авторства.

## Публикация

Выполняйте только в папке шаблона, после выбора нужного аккаунта GitHub. Если Git уже инициализирован, первую команду пропустите.

```bash
git init -b main
git status --short --untracked-files=all
git add --all
git diff --cached --stat
git diff --cached --name-only
git commit -m "Initialize Learning Mentor template"
```

Затем через интерфейс GitHub создайте пустой репозиторий с выбранным именем. Не добавляйте в нём автоматически README или LICENSE, они уже есть в проекте. Скопируйте действительный HTTPS или SSH URL, затем выполните (заменив значение на свой URL):

```bash
git remote add origin YOUR_REPOSITORY_URL
git push -u origin main
```

Если предпочитаете GitHub CLI, после локального коммита и авторизации можно создать репозиторий через `gh repo create ai-learning-mentor --source=. --private --remote=origin --push` и затем выбрать видимость и параметры шаблона. Публикуйте только после проверки доступа и содержимого.

В Settings репозитория включите **Template repository**, если хотите кнопку **Use this template**. Заполните About и Topics, после запуска CI проверьте вкладку Actions. Для первого релиза удобна версия `v0.1.0`. Не публикуйте учебные данные в issues, PR или release assets.

[GitHub: создание репозитория из шаблона](https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-template-repository)

## Проверка перед отправкой

```bash
python3 -X utf8 -B -m unittest discover -s tests -v
python3 -X utf8 mentor.py validate examples/programming.json
python3 -X utf8 mentor.py validate examples/language.json
git diff --cached --name-only
git status --short --ignored
```

Сами настройки CI уже включены. Работу в конкретных агентах, на принтере и сканере следует проверять отдельно на настоящем учебном курсе и разрешённом оборудовании. В публичном репозитории оставляйте только обезличенные синтетические примеры.
