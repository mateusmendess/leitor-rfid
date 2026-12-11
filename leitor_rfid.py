"""
Leitor de Cartão RFID - interface modernizada.

Modernizado por Mateus Mendes - https://www.linkedin.com/in/mateus-mendes-730789237/
Base original: @luisnetojc - https://www.linkedin.com/in/luisnetojc/

Como o programa funciona (resumo):
  1. Uma THREAD em segundo plano fica esperando um cartão no leitor (PC/SC).
  2. Quando um cartão encosta, ela pede o UID ao leitor (comando APDU FF CA 00 00 04).
  3. O resultado é colocado numa FILA (queue).
  4. A tela (thread principal) olha a fila a cada 100 ms e se atualiza.

Por que tanta separação? O Tkinter/CustomTkinter NÃO é "thread-safe": só a thread
principal pode mexer nos widgets. Se a leitura rodasse na mesma thread da tela
(como no programa original), a janela congelava enquanto esperava o cartão.
"""

import queue
import threading
import webbrowser

import customtkinter as ctk

# O import do pyscard fica protegido: se a biblioteca ou o serviço de leitor
# de cartões não existir, a janela ainda abre e mostra um aviso claro.
try:
    from smartcard.CardRequest import CardRequest
    from smartcard.CardType import AnyCardType
    from smartcard.Exceptions import CardRequestTimeoutException
    from smartcard.System import readers
    from smartcard.util import toHexString

    SMARTCARD_DISPONIVEL = True
except ImportError:
    SMARTCARD_DISPONIVEL = False


# ----------------------------------------------------------------------------
# Lógica de leitura (a mesma do programa original)
# ----------------------------------------------------------------------------

# FF CA 00 00 04 = "GET DATA / UID" do padrão PC/SC, pedindo 4 bytes.
COMANDO_UID = [0xFF, 0xCA, 0x00, 0x00, 0x04]

URL_AUTOR_ORIGINAL = "https://www.linkedin.com/in/luisnetojc/"
URL_MODERNIZACAO = "https://www.linkedin.com/in/mateus-mendes-730789237/"


def generate_pin_from_id(tag_id: str) -> str:
    """Inverte a ordem dos bytes do UID. Ex.: 'A1B2C3D4' -> 'D4C3B2A1'."""
    pairs = [tag_id[i : i + 2] for i in range(0, len(tag_id), 2)]
    return "".join(pairs[::-1])


class LeitorWorker(threading.Thread):
    """Thread que lê os cartões e avisa a tela por meio de uma fila de eventos.

    Eventos enviados:
      ("leitor", True/False, nome)  -> leitor conectado ou não
      ("ok", tag_id, pin_hex, pin_dec)
      ("erro", mensagem)
    """

    def __init__(self, eventos: "queue.Queue"):
        super().__init__(daemon=True)  # daemon: morre junto com o programa
        self.eventos = eventos
        self._parar = threading.Event()

    def parar(self):
        self._parar.set()

    def run(self):
        if not SMARTCARD_DISPONIVEL:
            self.eventos.put(("leitor", False, "Biblioteca pyscard não encontrada"))
            return

        while not self._parar.is_set():
            try:
                lista = readers()
                if not lista:
                    self.eventos.put(("leitor", False, "Leitor não encontrado"))
                    self._parar.wait(2)
                    continue
                self.eventos.put(("leitor", True, str(lista[0])))

                # timeout curto (1 s): assim o laço volta a checar se o
                # leitor foi desconectado e se o programa está fechando.
                pedido = CardRequest(timeout=1, cardType=AnyCardType())
                servico = pedido.waitforcard()
            except CardRequestTimeoutException:
                continue  # ninguém encostou o cartão ainda; tenta de novo
            except Exception:
                self.eventos.put(("leitor", False, "Leitor não encontrado"))
                self._parar.wait(2)
                continue

            self._ler_cartao(servico)

    def _ler_cartao(self, servico):
        conexao = servico.connection
        try:
            conexao.connect()
            resposta, sw1, sw2 = conexao.transmit(COMANDO_UID)

            if sw1 == 0x90 and sw2 == 0x00:  # 90 00 = comando executado com sucesso
                tag_id = toHexString(resposta).replace(" ", "")
                pin_hex = generate_pin_from_id(tag_id)
                pin_dec = int(pin_hex, 16)
                self.eventos.put(("ok", tag_id, pin_hex, pin_dec))
            else:
                self.eventos.put(("erro", f"O leitor respondeu com o código {sw1:02X}{sw2:02X}."))

            self._esperar_retirar(conexao)
        except Exception:
            self.eventos.put(("erro", "O cartão saiu antes de terminar a leitura."))
            self._parar.wait(1)
        finally:
            try:
                conexao.disconnect()
            except Exception:
                pass

    def _esperar_retirar(self, conexao):
        """Fica perguntando ao cartão se ainda está lá. Quando falha, ele saiu.

        Sem isso, o mesmo cartão seria lido sem parar enquanto estivesse encostado.
        """
        while not self._parar.is_set():
            try:
                conexao.transmit(COMANDO_UID)
            except Exception:
                return
            self._parar.wait(0.3)


# ----------------------------------------------------------------------------
# Interface
# ----------------------------------------------------------------------------

# Cores no formato (modo claro, modo escuro). O CustomTkinter escolhe sozinho
# conforme o tema do Windows.
COR_AZUL = ("#2563EB", "#60A5FA")
COR_VERDE = ("#16A34A", "#4ADE80")
COR_VERMELHO = ("#DC2626", "#F87171")
COR_AZUL_FUNDO = ("#DBEAFE", "#1E3A5F")
COR_VERDE_FUNDO = ("#DCFCE7", "#14532D")
COR_VERMELHO_FUNDO = ("#FEE2E2", "#5B1A1A")
COR_CAMPO = ("#F1F5F9", "#1F2937")
COR_TEXTO_SUAVE = ("#64748B", "#94A3B8")

ESTADOS = {
    "espera": ("RFID", COR_AZUL, COR_AZUL_FUNDO),
    "ok": ("OK", COR_VERDE, COR_VERDE_FUNDO),
    "erro": ("!", COR_VERMELHO, COR_VERMELHO_FUNDO),
}


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("system")
        ctk.set_default_color_theme("blue")

        self.title("Leitor de Cartão")
        self.geometry("420x600")
        self.minsize(380, 560)

        self.eventos: "queue.Queue" = queue.Queue()
        self.leitor_ok = None  # None = ainda não sabemos
        self.pin_hex = ""

        self._montar_tela()

        self.worker = LeitorWorker(self.eventos)
        self.worker.start()
        self.protocol("WM_DELETE_WINDOW", self._fechar)
        self.after(100, self._processar_eventos)

    # ---- montagem dos widgets ------------------------------------------------

    def _montar_tela(self):
        self.grid_columnconfigure(0, weight=1)

        # Linha de status do leitor
        topo = ctk.CTkFrame(self, fg_color="transparent")
        topo.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 0))
        self.lbl_ponto = ctk.CTkLabel(topo, text="●", font=("Segoe UI", 14), text_color=COR_TEXTO_SUAVE)
        self.lbl_ponto.pack(side="left")
        self.lbl_leitor = ctk.CTkLabel(
            topo, text="Procurando leitor…", font=("Segoe UI", 13), text_color=COR_TEXTO_SUAVE
        )
        self.lbl_leitor.pack(side="left", padx=(6, 0))

        # Círculo + mensagem principal
        self.circulo = ctk.CTkFrame(self, width=96, height=96, corner_radius=48)
        self.circulo.grid(row=1, column=0, pady=(24, 12))
        self.circulo.grid_propagate(False)
        self.circulo.grid_rowconfigure(0, weight=1)
        self.circulo.grid_columnconfigure(0, weight=1)
        self.lbl_icone = ctk.CTkLabel(self.circulo, text="RFID", font=("Segoe UI", 20, "bold"))
        self.lbl_icone.grid(row=0, column=0)

        self.lbl_titulo = ctk.CTkLabel(self, text="Aproxime o cartão", font=("Segoe UI", 22, "bold"))
        self.lbl_titulo.grid(row=2, column=0)
        self.lbl_sub = ctk.CTkLabel(
            self,
            text="A leitura é automática, não precisa clicar.",
            font=("Segoe UI", 13),
            text_color=COR_TEXTO_SUAVE,
            wraplength=340,
        )
        self.lbl_sub.grid(row=3, column=0, pady=(2, 18))

        # Campos de resultado
        self.val_id = self._criar_campo(4, "ID da tag", self._copiar_id, grande=False)
        self.val_pin = self._criar_campo(5, "PIN", self._copiar_pin, grande=True)
        self.lbl_hex = ctk.CTkLabel(
            self, text="", font=("Segoe UI", 12), text_color=COR_TEXTO_SUAVE, anchor="w"
        )
        self.lbl_hex.grid(row=6, column=0, sticky="w", padx=28)

        # Rodapé com os créditos
        rodape = ctk.CTkFrame(self, fg_color="transparent")
        rodape.grid(row=7, column=0, pady=(24, 14))
        # Dois créditos clicáveis: quem modernizou e o autor da base original.
        self._criar_link(rodape, "Modernizado por Mateus Mendes", URL_MODERNIZACAO)
        self._criar_link(rodape, "Base original: @luisnetojc", URL_AUTOR_ORIGINAL)

        self._definir_estado("espera")

    def _criar_link(self, pai, texto, url):
        """Cria um texto azul sublinhado que abre o endereço no navegador ao clicar."""
        link = ctk.CTkLabel(
            pai,
            text=texto,
            font=("Segoe UI", 12, "underline"),
            text_color=COR_AZUL,
            cursor="hand2",
        )
        link.pack(pady=1)
        link.bind("<Button-1>", lambda _e: webbrowser.open(url))

    def _criar_campo(self, linha, rotulo, ao_copiar, grande):
        bloco = ctk.CTkFrame(self, fg_color="transparent")
        bloco.grid(row=linha, column=0, sticky="ew", padx=24, pady=(0, 10))
        bloco.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(bloco, text=rotulo, font=("Segoe UI", 12), text_color=COR_TEXTO_SUAVE, anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        caixa = ctk.CTkFrame(bloco, fg_color=COR_CAMPO, corner_radius=10)
        caixa.grid(row=1, column=0, sticky="ew")
        caixa.grid_columnconfigure(0, weight=1)

        valor = ctk.CTkLabel(
            caixa,
            text="—",
            font=("Consolas", 26 if grande else 18, "bold" if grande else "normal"),
            anchor="w",
        )
        valor.grid(row=0, column=0, sticky="w", padx=14, pady=12)

        botao = ctk.CTkButton(caixa, text="Copiar", width=76, height=30, command=lambda: ao_copiar(botao))
        botao.grid(row=0, column=1, padx=(0, 10))
        return valor

    # ---- estados da tela -----------------------------------------------------

    def _definir_estado(self, estado, titulo=None, subtitulo=None):
        icone, cor, cor_fundo = ESTADOS[estado]
        self.lbl_icone.configure(text=icone, text_color=cor)
        self.circulo.configure(fg_color=cor_fundo)
        if titulo:
            self.lbl_titulo.configure(text=titulo)
        if subtitulo:
            self.lbl_sub.configure(text=subtitulo)

    def _atualizar_leitor(self, conectado, nome):
        self.lbl_ponto.configure(text_color=COR_VERDE if conectado else COR_VERMELHO)
        self.lbl_leitor.configure(text=nome)
        if self.leitor_ok is not conectado:
            self.leitor_ok = conectado
            if conectado:
                self._definir_estado("espera", "Aproxime o cartão", "A leitura é automática, não precisa clicar.")
            else:
                self._definir_estado(
                    "erro", "Leitor não encontrado", "Confira se o leitor está no USB. Ele volta sozinho."
                )

    # ---- fila de eventos -----------------------------------------------------

    def _processar_eventos(self):
        try:
            while True:
                evento = self.eventos.get_nowait()
                tipo = evento[0]
                if tipo == "leitor":
                    self._atualizar_leitor(evento[1], evento[2])
                elif tipo == "ok":
                    _, tag_id, pin_hex, pin_dec = evento
                    self.pin_hex = pin_hex
                    self.val_id.configure(text=tag_id)
                    self.val_pin.configure(text=str(pin_dec))
                    self.lbl_hex.configure(text=f"PIN em hexadecimal: {pin_hex}")
                    self._definir_estado("ok", "Cartão lido", "Encoste outro cartão para ler de novo.")
                elif tipo == "erro":
                    self._definir_estado("erro", "Não deu para ler", f"{evento[1]} Tente de novo.")
        except queue.Empty:
            pass
        self.after(100, self._processar_eventos)  # agenda a próxima checagem

    # ---- copiar --------------------------------------------------------------

    def _copiar(self, texto, botao):
        if not texto or texto == "—":
            return
        self.clipboard_clear()
        self.clipboard_append(texto)
        botao.configure(text="Copiado")
        self.after(1500, lambda: botao.configure(text="Copiar"))

    def _copiar_id(self, botao):
        self._copiar(self.val_id.cget("text"), botao)

    def _copiar_pin(self, botao):
        self._copiar(self.val_pin.cget("text"), botao)

    def _fechar(self):
        self.worker.parar()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
