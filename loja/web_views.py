"""Interface grafica da loja (Caminho A: o Django monta o HTML no servidor).

Estas views NAO sao a API. A API (loja/views.py) devolve JSON para um programa
consumir; estas devolvem HTML pronto para um humano ver na tela. As duas falam
com os MESMOS models - muda so o formato de saida: Serializer -> JSON la,
template -> HTML aqui.

Autenticacao tambem muda: a API usa token JWT, estas paginas usam o login de
SESSAO padrao do Django (cookie). Por isso o @login_required, e nao uma
permission_classes do DRF.
"""
from decimal import Decimal
from django.contrib.auth import login
from django.contrib.auth.forms import UserCreationForm
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.db import transaction
from django.views.decorators.http import require_http_methods
from .models import ItemPedido, Jogo, Pedido


# Transicoes de status permitidas pela interface, a partir de cada status atual.
# Seguem o ciclo de vida natural do pedido - e cada uma exercita o signal de um
# jeito diferente:
#   aguardando -> pago        o signal BAIXA o estoque
#   pago/enviado -> cancelado o signal DEVOLVE o estoque
#   aguardando -> cancelado   o signal NAO mexe (nunca chegou a baixar)
TRANSICOES = {
    Pedido.Status.AGUARDANDO: [Pedido.Status.PAGO, Pedido.Status.CANCELADO],
    Pedido.Status.PAGO: [Pedido.Status.ENVIADO, Pedido.Status.CANCELADO],
    Pedido.Status.ENVIADO: [Pedido.Status.CANCELADO],
    Pedido.Status.CANCELADO: [],
}

def obter_carrinho(request):
    carrinho = request.session.get("carrinho", {})

    if not isinstance(carrinho, dict):
        carrinho = {}

    carrinho_limpo = {}

    for jogo_id, quantidade in carrinho.items():
        try:
            jogo_id = str(int(jogo_id))
            quantidade = int(quantidade)
        except (TypeError, ValueError):
            continue

        if quantidade > 0:
            carrinho_limpo[jogo_id] = quantidade

    if carrinho_limpo != carrinho:
        request.session["carrinho"] = carrinho_limpo
        request.session.modified = True

    return carrinho_limpo


@require_POST
def jogo_adicionar_ao_carrinho(request, pk):
    jogo = get_object_or_404(Jogo, pk=pk)

    if not jogo.ativo or jogo.estoque <= 0:
        messages.error(request, "Este jogo não está disponível.")
        return redirect("web:jogo_detail", pk=pk)

    carrinho = obter_carrinho(request)

    jogo_id = str(jogo.id)

    try:
        quantidade = int(request.POST.get("quantidade", 1))
    except (TypeError, ValueError):
        quantidade = 0

    if quantidade < 1:
        messages.error(request, "Quantidade inválida.")
        return redirect("web:jogo_detail", pk=pk)

    quantidade_atual = carrinho.get(jogo_id, 0)

    if quantidade_atual + quantidade > jogo.estoque:
        messages.error(
            request,
            f"Estoque insuficiente. Disponível: "
            f"{jogo.estoque - quantidade_atual}."
        )
        return redirect("web:jogo_detail", pk=pk)

    carrinho[jogo_id] = quantidade_atual + quantidade

    request.session["carrinho"] = carrinho
    request.session.modified = True

    messages.success(
        request,
        f"{jogo.titulo} adicionado ao carrinho!"
    )

    return redirect("web:carrinho")

def carrinho(request):
    dados = montar_dados_carrinho(request)

    return render(
        request,
        "loja/carrinho.html",
        dados
    )

@require_POST
def carrinho_remover_item(request, pk):
    carrinho = obter_carrinho(request)

    jogo_id = str(pk)

    if jogo_id in carrinho:
        del carrinho[jogo_id]

        request.session["carrinho"] = carrinho
        request.session.modified = True

        messages.success(request, "Jogo removido do carrinho.")

    return redirect("web:carrinho")

@require_POST
def carrinho_atualizar_item(request, pk):
    jogo = get_object_or_404(Jogo, pk=pk)
    carrinho = obter_carrinho(request)
    jogo_id = str(jogo.id)

    if jogo_id not in carrinho:
        messages.error(request, "Este jogo não está no carrinho.")
        return redirect("web:carrinho")

    try:
        quantidade = int(request.POST.get("quantidade", 0))
    except (TypeError, ValueError):
        quantidade = 0

    if quantidade < 1:
        messages.error(request, "Quantidade inválida.")
        return redirect("web:carrinho")

    if not jogo.ativo or jogo.estoque <= 0:
        messages.error(request, f"{jogo.titulo} não está disponível.")
        return redirect("web:carrinho")

    if quantidade > jogo.estoque:
        messages.error(
            request,
            f"Estoque insuficiente para {jogo.titulo}. Disponível: {jogo.estoque}."
        )
        return redirect("web:carrinho")

    carrinho[jogo_id] = quantidade
    request.session["carrinho"] = carrinho
    request.session.modified = True

    messages.success(request, f"Quantidade de {jogo.titulo} atualizada.")
    return redirect("web:carrinho")

def montar_dados_carrinho(request):
    carrinho = obter_carrinho(request)

    jogos = (
        Jogo.objects
        .select_related("desenvolvedora")
        .filter(pk__in=[int(pk) for pk in carrinho])
    )

    jogos_por_id = {
        str(jogo.id): jogo
        for jogo in jogos
    }

    itens = []
    total = Decimal("0.00")
    disponiveis = True

    for jogo_id, quantidade in carrinho.items():

        jogo = jogos_por_id.get(jogo_id)

        if jogo is None:
            continue

        subtotal = jogo.preco * quantidade

        item_disponivel = (
            jogo.ativo and jogo.estoque >= quantidade
        )

        itens.append({
            "jogo": jogo,
            "quantidade": quantidade,
            "subtotal": subtotal,
            "disponivel": item_disponivel,
        })

        total += subtotal

        if not item_disponivel:
            disponiveis = False

    # Retira da sessão jogos que não existem mais.
    ids_validos = {
        str(item["jogo"].id)
        for item in itens
    }

    if ids_validos != set(carrinho.keys()):
        carrinho = {
            jogo_id: quantidade
            for jogo_id, quantidade in carrinho.items()
            if jogo_id in ids_validos
        }

        request.session["carrinho"] = carrinho
        request.session.modified = True

    return {
        "itens": itens,
        "total": total,
        "carrinho_valido": bool(itens) and disponiveis,
    }


@login_required
@require_http_methods(["GET", "POST"])
def finalizar_compra(request):

    # GET: mostra a confirmação da compra.
    if request.method == "GET":

        dados = montar_dados_carrinho(request)

        if not dados["itens"]:
            messages.warning(request, "Seu carrinho está vazio.")
            return redirect("web:carrinho")

        if not dados["carrinho_valido"]:
            messages.error(
                request,
                "Existem jogos indisponíveis ou com estoque insuficiente."
            )
            return redirect("web:carrinho")

        return render(
            request,
            "loja/finalizar_compra.html",
            dados
        )

    carrinho = obter_carrinho(request)

    if not carrinho:
        messages.warning(request, "Seu carrinho está vazio.")
        return redirect("web:carrinho")

    with transaction.atomic():

        ids = [int(pk) for pk in carrinho.keys()]

        jogos = (
            Jogo.objects
            .select_for_update()
            .filter(pk__in=ids)
            .order_by("pk")
        )

        jogos_por_id = {
            str(jogo.id): jogo
            for jogo in jogos
        }

        erros = []

        for jogo_id, quantidade in carrinho.items():

            jogo = jogos_por_id.get(jogo_id)

            if jogo is None:
                erros.append("Um dos jogos não existe mais.")
                continue

            if not jogo.ativo:
                erros.append(f"{jogo.titulo} não está mais disponível.")

            elif quantidade > jogo.estoque:
                erros.append(
                    f"Estoque insuficiente para {jogo.titulo}. "
                    f"Disponível: {jogo.estoque}."
                )

        if erros:
            for erro in erros:
                messages.error(request, erro)

            return redirect("web:carrinho")

        pedido = Pedido.objects.create(
            cliente=request.user,
            status=Pedido.Status.AGUARDANDO
        )

        for jogo_id, quantidade in carrinho.items():

            jogo = jogos_por_id[jogo_id]

            ItemPedido.objects.create(
                pedido=pedido,
                jogo=jogo,
                quantidade=quantidade,
                preco_praticado=jogo.preco
            )

    request.session["carrinho"] = {}
    request.session.modified = True

    messages.success(
        request,
        f"Pedido #{pedido.id} criado com sucesso!"
    )

    return redirect("web:pedido_detail", pk=pedido.pk)

def jogo_list(request):
    # select_related (FK) + prefetch_related (M2M) trazem desenvolvedora e
    # generos na mesma ida ao banco. Sem isso, o template dispararia uma
    # consulta por jogo ao pedir jogo.desenvolvedora.nome (problema N+1).
    jogos = (
        Jogo.objects
        .select_related("desenvolvedora")
        .prefetch_related("generos")
        .order_by("titulo")
    )
    return render(request, "loja/jogo_list.html", {"jogos": jogos})


def jogo_detail(request, pk):
    jogo = get_object_or_404(
        Jogo.objects.select_related("desenvolvedora").prefetch_related("generos"),
        pk=pk,
    )
    return render(request, "loja/jogo_detail.html", {"jogo": jogo})



@login_required  # pagina protegida: pedido e dado do cliente, exige estar logado
def pedido_list(request):
    pedidos = (
        Pedido.objects
        .select_related("cliente")
        .prefetch_related("itens__jogo")
        .order_by("-criado_em")
    )
    return render(request, "loja/pedido_list.html", {"pedidos": pedidos})

@login_required
@require_POST
def pedido_adicionar_ao_carrinho(request, pk):
    pedido = get_object_or_404(
        Pedido,
        pk=pk,
        cliente=request.user
    )

    carrinho = request.session.get("carrinho", {})

    adicionados = 0
    ignorados = 0

    for item in pedido.itens.select_related("jogo"):
        jogo = item.jogo
        jogo_id = str(jogo.id)

        if not jogo.ativo or jogo.estoque <= 0:
            ignorados += 1
            continue

        quantidade_atual = int(carrinho.get(jogo_id, 0))
        estoque_disponivel = jogo.estoque - quantidade_atual

        if estoque_disponivel <= 0:
            ignorados += 1
            continue

        quantidade_adicionar = min(
            item.quantidade,
            estoque_disponivel
        )

        carrinho[jogo_id] = quantidade_atual + quantidade_adicionar
        adicionados += 1

    request.session["carrinho"] = carrinho
    request.session.modified = True

    if adicionados:
        messages.success(
            request,
            "Itens do pedido adicionados ao carrinho."
        )

    if ignorados:
        messages.warning(
            request,
            f"{ignorados} item(ns) não foram adicionados por falta de estoque ou indisponibilidade."
        )

    return redirect("web:pedido_detail", pk=pedido.pk)

@login_required
def pedido_detail(request, pk):
    pedido = get_object_or_404(
        Pedido.objects.select_related("cliente").prefetch_related("itens__jogo"),
        pk=pk,
    )
    # O subtotal de cada item e o total do pedido sao calculados aqui, na view.
    # O preco_praticado ja esta congelado em cada item (nao muda se o jogo
    # mudar de preco depois), entao e so multiplicar. Faco em Python para nao
    # precisar mexer no model so por causa da tela.
    itens = list(pedido.itens.all())
    for item in itens:
        item.subtotal = item.quantidade * item.preco_praticado
    total = sum((item.subtotal for item in itens), Decimal("0.00"))

    # Botoes de status que a tela vai oferecer, ja com o rotulo legivel.
    proximos = TRANSICOES.get(pedido.status, [])
    transicoes = [(s, Pedido.Status(s).label) for s in proximos]

    return render(
        request,
        "loja/pedido_detail.html",
        {"pedido": pedido, "itens": itens, "total": total, "transicoes": transicoes},
    )


@login_required
def pedido_mudar_status(request, pk):
    """Muda o status do pedido e deixa o signal cuidar do estoque.

    So aceita POST e so permite as transicoes de TRANSICOES - assim a interface
    nao cria estados estranhos (ex.: voltar de pago para aguardando, que
    deixaria o estoque baixado sem o pedido estar pago).
    """
    pedido = get_object_or_404(Pedido, pk=pk)
    novo = request.POST.get("status")
    permitidos = TRANSICOES.get(pedido.status, [])

    if request.method == "POST" and novo in permitidos:
        # Mercado: nao deixa pagar sem estoque (mesma regra da API).
        faltando = pedido.itens_sem_estoque() if novo == Pedido.Status.PAGO else []
        if faltando:
            nomes = ", ".join(
                f"{i.jogo} (tem {i.jogo.estoque}, pediu {i.quantidade})" for i in faltando
            )
            messages.error(request, f"Não dá para pagar: estoque insuficiente — {nomes}.")
            return redirect("web:pedido_detail", pk=pedido.pk)

        anterior = pedido.status
        pedido.status = novo
        pedido.save()  # <-- baixa ou devolve o estoque

        # A mensagem so narra, para a tela, o que o signal acabou de fazer
        if novo == Pedido.Status.PAGO:
            efeito = "o signal baixou o estoque"
        elif novo == Pedido.Status.CANCELADO and anterior in (
            Pedido.Status.PAGO,
            Pedido.Status.ENVIADO,
        ):
            efeito = "o signal devolveu o estoque"
        else:
            efeito = "o estoque nao mudou"
        messages.success(
            request,
            f"Pedido #{pedido.id}: status alterado para "
            f"{pedido.get_status_display()} — {efeito}.",
        )

    return redirect("web:pedido_detail", pk=pedido.pk)

@require_http_methods(["GET", "POST"])
def cadastro(request):

    if request.user.is_authenticated:
        return redirect("web:jogo_list")

    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            usuario = form.save()
            login(request, usuario)  
            messages.success(request, f"Conta criada! Bem-vindo(a), {usuario.username}.")
            return redirect("web:jogo_list")
    else:
        form = UserCreationForm()

    return render(request, "loja/cadastro.html", {"form": form})
