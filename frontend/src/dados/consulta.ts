/** Consulta da URL com `chave` trocada por `valores` (repetida; lista vazia tira a chave). */
export function trocarNaConsulta(
  atual: URLSearchParams,
  chave: string,
  valores: string[],
): URLSearchParams {
  const nova = new URLSearchParams(atual);
  nova.delete(chave);
  for (const v of valores) nova.append(chave, v);
  return nova;
}
