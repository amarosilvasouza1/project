@echo off
:: Pega o caminho absoluto da pasta onde este arquivo .bat esta
set "DIR=%~dp0"

echo [NILA] Iniciando assistente...
echo [NILA] Localizando ambiente Python...

:: Tenta usar o Python do ambiente virtual se existir
if exist "%DIR%.venv\Scripts\python.exe" (
    start /b "" "%DIR%.venv\Scripts\python.exe" "%DIR%transcrever.py"
) else (
    :: Fallback para o python do sistema
    start /b "" python "%DIR%transcrever.py"
)

echo [NILA] Assistente disparado em segundo plano.
echo [NILA] Os logs de carregamento aparecerao abaixo, mas voce ja pode usar o terminal livremente.
echo --------------------------------------------------
