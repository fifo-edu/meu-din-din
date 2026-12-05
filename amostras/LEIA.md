# Amostras

Dois extratos OFX inventados (conta Itaú e cartão Nubank, setembro a dezembro de 2026),
usados nos testes. `painel_esperado.json` é a resposta do backend Python para eles; o teste
`nucleo/test/paridade.test.ts` confere que o núcleo TypeScript do celular responde igual.

Se mudar alguma regra, gere de novo o esperado com o Python e rode os dois conjuntos de testes.
