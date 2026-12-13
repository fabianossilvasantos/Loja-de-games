import { Suspense } from "react";

const API = "http://127.0.0.1:8000/api";

async function buscarJogos() {
  const resposta = await fetch(`${API}/jogos/`, { cache: "no-store" });
  if (!resposta.ok) {
    throw new Error(`Erro ${resposta.status} ao buscar jogos`);
  }
  const dados = await resposta.json();
  // Com paginacao no DRF, a lista vem em "results"; sem paginacao, vem direto.
  return Array.isArray(dados) ? dados : dados.results;
}

// Componente que busca os dados: fica dentro do <Suspense>.
async function ListaJogos() {
  const jogos = await buscarJogos();

  return (
    <>
      <p>{jogos.length} jogo(s) no acervo</p>

      <ul>
        {jogos.map((jogo) => (
          <li key={jogo.id}>
            <strong>{jogo.titulo}</strong> — {jogo.desenvolvedora.nome} — R$ {jogo.preco}
            {" "}
            {jogo.ativo && jogo.estoque > 0 ? "(à venda)" : "(indisponível)"}
          </li>
        ))}
      </ul>
    </>
  );
}

// A pagina em si: mostra o titulo na hora e "Carregando..." ate a lista chegar.
export default function Catalogo() {
  return (
    <main style={{ maxWidth: 900, margin: "40px auto", padding: "0 16px" }}>
      <h1>Catálogo</h1>

      <Suspense fallback={<p>Carregando jogos...</p>}>
        <ListaJogos />
      </Suspense>
    </main>
  );
}