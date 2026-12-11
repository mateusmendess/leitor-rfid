# Leitor de Cartão RFID

Programa de desktop (Windows) que lê o ID de cartões RFID em um leitor PC/SC
(testado com ACR122) e mostra o ID da tag e o PIN gerado a partir dele.

A leitura é automática: basta encostar o cartão no leitor.

## Como o PIN é gerado

1. O leitor devolve o UID do cartão (4 bytes), por exemplo `A1B2C3D4`.
2. A ordem dos bytes é invertida: `D4C3B2A1`.
3. O resultado é convertido de hexadecimal para decimal: `3569595041`.

## Como rodar

Requer Python 3.11 ou superior e um leitor PC/SC conectado.

```powershell
pip install -r requirements.txt
python leitor_rfid.py
```

## Como gerar o .exe

```powershell
pip install -r requirements-dev.txt
pyinstaller --onefile --windowed --name Leitor_Rfid --collect-all customtkinter leitor_rfid.py
```

O executável fica em `dist\Leitor_Rfid.exe`.

## Créditos

- Modernizado por [Mateus Mendes](https://www.linkedin.com/in/mateus-mendes-730789237/)
- Base original: [@luisnetojc](https://www.linkedin.com/in/luisnetojc/)
