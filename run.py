import sys
import io
import os
import uvicorn

# Força codificação UTF-8 no stdout/stderr do Windows
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

if __name__ == "__main__":
    print("=" * 60)
    print(">> OLX BRASIL - CONSULTADOR, VALIDADOR & PAINEL SUPREMO")
    print(">> BLINDAGEM ATIVA: Anti-DDoS, Camuflagem de Headers, Anti-Copia")
    print(">> Servidor rodando em: http://127.0.0.1:8000")
    if os.environ.get("ADMIN_SECRET_KEY"):
        print(">> Admin Supremo: autenticação via ADMIN_SECRET_KEY (env)")
    else:
        print(">> Admin Supremo: defina ADMIN_SECRET_KEY no ambiente para habilitar login admin")
    print("=" * 60)
    uvicorn.run("backend.app:app", host="127.0.0.1", port=8000, reload=True)
