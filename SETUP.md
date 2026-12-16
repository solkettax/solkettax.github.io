# Первый запуск на Windows

Установите Node.js 24 и Python 3.12. Откройте PowerShell в папке проекта. Оба приложения запускаются на вашем компьютере.

```powershell
node --version
py -3.12 --version
npm ci
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm run build
.\.venv\Scripts\python.exe scripts/serve.py
```

Откройте http://127.0.0.1:4322/. Остановка сервера по Ctrl+C. Для импорта указывайте путь к Python из виртуальной среды или активируйте её командой `.\.venv\Scripts\Activate.ps1`. При ограничениях PowerShell пользуйтесь полным путём к интерпретатору.

## Закрытая витрина

```powershell
$env:PRESS_HOME = Join-Path $env:USERPROFILE ".savenko-press"
.\.venv\Scripts\python.exe -m importer scan-folder "$env:USERPROFILE\incoming"
.\.venv\Scripts\python.exe -m importer review
Start-Process "$env:PRESS_HOME\review\index.html"
.\.venv\Scripts\python.exe -m importer preview --parts card,text
npm run local
.\.venv\Scripts\python.exe scripts/serve.py --local
```

Откройте http://127.0.0.1:4321/. Добавляйте `images` и `crop` к частям предпросмотра в процессе сверки. Команды `preview` и `npm run local` повторяйте после изменения карточки. Подробный сценарий редактирования есть в [IMPORT.md](IMPORT.md).

Если браузер не открывает локальный HTML сверки, выполните `.\.venv\Scripts\python.exe scripts/serve.py --review` и откройте http://127.0.0.1:4323/.
