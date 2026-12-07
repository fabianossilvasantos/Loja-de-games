
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from loja.models import Genero, Desenvolvedora, Jogo


GENEROS = [
    "Ação",
    "Aventura",
    "RPG",
    "Corrida",
    "Estratégia",
    "Simulação",
]

DESENVOLVEDORAS = [
    {"nome": "Estúdio Aurora", "pais": "Brasil", "ano_fundacao": 2016},
    {"nome": "Pixel Forge", "pais": "Canadá", "ano_fundacao": 2012},
    {"nome": "Neon Tiger Games", "pais": "Japão", "ano_fundacao": 2015},
    {"nome": "North Star Studio", "pais": "Suécia", "ano_fundacao": 2011},
    {"nome": "Blue Harbor", "pais": "Portugal", "ano_fundacao": 2019},
]

JOGOS = [
    {
        "titulo": "Lendas de Eldoria",
        "preco": "129.90",
        "estoque": 15,
        "desenvolvedora": "Estúdio Aurora",
        "generos": ["Aventura", "RPG"],
    },
    {
        "titulo": "Velocidade Urbana",
        "preco": "89.90",
        "estoque": 20,
        "desenvolvedora": "Pixel Forge",
        "generos": ["Corrida"],
    },
    {
        "titulo": "Fronteira Estelar",
        "preco": "159.90",
        "estoque": 8,
        "desenvolvedora": "Neon Tiger Games",
        "generos": ["Ação", "Aventura"],
    },
    {
        "titulo": "Reino das Estratégias",
        "preco": "79.90",
        "estoque": 12,
        "desenvolvedora": "North Star Studio",
        "generos": ["Estratégia"],
    },
    {
        "titulo": "Ilha dos Mistérios",
        "preco": "99.90",
        "estoque": 10,
        "desenvolvedora": "Blue Harbor",
        "generos": ["Aventura"],
    },
    {
        "titulo": "Guardiões do Cristal",
        "preco": "119.90",
        "estoque": 7,
        "desenvolvedora": "Estúdio Aurora",
        "generos": ["RPG", "Ação"],
    },
    {
        "titulo": "Fazenda Pixel",
        "preco": "59.90",
        "estoque": 25,
        "desenvolvedora": "Pixel Forge",
        "generos": ["Simulação"],
    },
    {
        "titulo": "Sobrevivência Boreal",
        "preco": "139.90",
        "estoque": 5,
        "desenvolvedora": "North Star Studio",
        "generos": ["Aventura", "Estratégia"],
    },
]


class Command(BaseCommand):
    help = "Cadastra gêneros, desenvolvedoras e jogos de demonstração."

    def add_arguments(self, parser):
        parser.add_argument(
            "--demo",
            action="store_true",
            help="Cadastra os dados fixos de demonstração do catálogo.",
        )

    def handle(self, *args, **options):

        if not options["demo"]:
            raise CommandError(
                "Para cadastrar os dados de demonstração, "
                "execute com --demo."
            )

        self.mensagens = []

        self.contagem = {
            "generos": {"criados": 0, "existentes": 0, "ignorados": 0},
            "desenvolvedoras": {
                "criados": 0, "existentes": 0, "ignorados": 0
            },
            "jogos": {"criados": 0, "existentes": 0, "ignorados": 0},
        }

        generos = {}
        desenvolvedoras = {}

        # Tudo é gravado em uma única transação.
        with transaction.atomic():

            # 1. Criar ou localizar os gêneros.
            for nome in GENEROS:
                generos[nome] = self.obter_ou_criar(
                    Genero,
                    "nome",
                    nome,
                    {},
                    "generos",
                )

            # 2. Criar ou localizar as desenvolvedoras.
            for dados in DESENVOLVEDORAS:
                desenvolvedoras[dados["nome"]] = self.obter_ou_criar(
                    Desenvolvedora,
                    "nome",
                    dados["nome"],
                    {
                        "pais": dados["pais"],
                        "ano_fundacao": dados["ano_fundacao"],
                    },
                    "desenvolvedoras",
                )

            # 3. Criar os jogos e relacionar gêneros e desenvolvedoras.
            for dados in JOGOS:

                titulo = dados["titulo"]

                achados = list(
                    Jogo.objects.filter(titulo__iexact=titulo)
                )

                if len(achados) > 1:
                    self.ignorar(
                        "jogos",
                        titulo,
                        "existem vários jogos com esse título.",
                    )
                    continue

                if achados:
                    self.registrar_existente("jogos", titulo)
                    continue

                desenvolvedora = desenvolvedoras.get(
                    dados["desenvolvedora"]
                )

                generos_jogo = [
                    generos.get(nome)
                    for nome in dados["generos"]
                ]

                # Não cria o jogo se algum relacionamento estiver ambíguo.
                if desenvolvedora is None or any(
                    genero is None for genero in generos_jogo
                ):
                    self.ignorar(
                        "jogos",
                        titulo,
                        "desenvolvedora ou gênero não pôde ser identificado.",
                    )
                    continue

                jogo = Jogo.objects.create(
                    titulo=titulo,
                    preco=dados["preco"],
                    estoque=dados["estoque"],
                    ativo=True,
                    desenvolvedora=desenvolvedora,
                )

                jogo.generos.set(generos_jogo)

                self.contagem["jogos"]["criados"] += 1
                self.informar(f"Jogo criado: {titulo}")

        # 4. Exibir as mensagens após a gravação.
        for texto, aviso in self.mensagens:
            if aviso:
                self.stderr.write(self.style.WARNING(texto))
            else:
                self.stdout.write(texto)

        # 5. Resumo final.
        self.stdout.write("\nResumo do catálogo:")

        nomes = {
            "generos": "Gêneros",
            "desenvolvedoras": "Desenvolvedoras",
            "jogos": "Jogos",
        }

        for chave, nome in nomes.items():
            dados = self.contagem[chave]

            self.stdout.write(
                f"{nome}: "
                f"{dados['criados']} criados, "
                f"{dados['existentes']} já existiam, "
                f"{dados['ignorados']} ignorados."
            )

    def obter_ou_criar(self, model, campo, valor, defaults, tipo):

        achados = list(
            model.objects.filter(
                **{f"{campo}__iexact": valor}
            )
        )

        if len(achados) > 1:
            self.ignorar(
                tipo,
                valor,
                "existem vários registros com esse nome.",
            )
            return None

        if achados:
            self.registrar_existente(tipo, valor)
            return achados[0]

        registro = model.objects.create(
            **{campo: valor, **defaults}
        )

        self.contagem[tipo]["criados"] += 1
        self.informar(f"Criado: {valor}")

        return registro

    def registrar_existente(self, tipo, nome):
        self.contagem[tipo]["existentes"] += 1
        self.informar(f"Já existia: {nome}")

    def ignorar(self, tipo, nome, motivo):
        self.contagem[tipo]["ignorados"] += 1
        self.mensagens.append(
            (f"Ignorado: {nome} - {motivo}", True)
        )

    def informar(self, texto):
        self.mensagens.append((texto, False))
