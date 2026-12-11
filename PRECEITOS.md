# Preceitos de privacidade da Minha Bufunfa

Estes preceitos são a primeira camada do sistema. Todo código que fala com a
internet ou com a IA passa obrigatoriamente pelo módulo `meu_din_din.privacidade`,
que implementa as regras abaixo. Se uma regra for violada, o envio é bloqueado
(o sistema falha fechado, nunca aberto).

## P1. Os arquivos nunca saem do computador
Arquivos OFX, extratos, faturas e o banco de dados ficam só na máquina.
O portão de saída não aceita arquivos nem texto livre: aceita apenas
mensagens de tipos conhecidos (consulta de estabelecimento e resumo agregado).

## P2. Sair só o mínimo necessário
Para classificar um lançamento saem só: descrição, valor e data.
Para análises saem só totais agregados por categoria e período.
Nunca saem saldo, lista completa de lançamentos, instituição ou titular.

## P3. Anonimizar antes de enviar
Antes de qualquer envio, o anonimizador local remove ou troca por códigos:
CPF, CNPJ de pessoa, número de cartão, agência e conta, PIX (e-mail,
telefone, chave aleatória), nomes cadastrados pelo usuário.
A tabela que desfaz os códigos fica só no computador.

## P4. Conferir de novo depois de anonimizar
Depois da anonimização, o portão faz uma segunda verificação. Se ainda
houver algo com cara de dado pessoal, o envio é bloqueado e registrado.

## P5. Pesquisa na internet só com o estabelecimento
Quando a IA pesquisa na web, a consulta leva apenas o nome do
estabelecimento já anonimizado, nunca valores, datas ou dados do usuário.

## P6. Tudo o que sai fica registrado
Cada envio (ou bloqueio) é gravado num registro local encadeado por hash,
de modo que qualquer alteração posterior no registro é detectável.
O usuário pode conferir exatamente o que saiu, quando e para quê.

## P7. O usuário pode desligar a IA
Existe um interruptor. Com a IA desligada, nada sai, e o sistema continua
funcionando só com as regras locais.

## P8. Canal protegido
Os envios usam apenas HTTPS com verificação de certificado. O servidor local
aceita conexões só da própria máquina (127.0.0.1).

## P9. Consulta não pedida gera alerta imediato
Só saem consultas com finalidades que o usuário autorizou (por exemplo,
classificar lançamento, pesquisar estabelecimento, análise mensal).
Qualquer outra tentativa, ou qualquer bloqueio dos preceitos acima, é tratada
como consulta não pedida: é bloqueada e o usuário recebe um aviso na hora por
WhatsApp e por e-mail. O aviso não leva dado pessoal, só a finalidade, o
motivo e a hora. Se um canal de aviso falhar, o outro é tentado e a falha
fica registrada; o envio continua bloqueado.

Finalidade "verificar_atualizacao" (programa de computador): uma vez por dia, só se
o interruptor "Procurar atualizações" estiver ligado, o programa lê um arquivo
público com o número da última versão. Nada do usuário é enviado; cada consulta
entra no registro (P6). O programa só avisa e mostra o link: não baixa nem instala nada.

Finalidade "cobranca_link" (link de pagamento): só existe depois que o usuário
conecta a própria conta Mercado Pago ou guarda um link recebido. Ao Mercado Pago
da própria pessoa vão o valor, a descrição e um código aleatório da cobrança; ao
servidor de aviso da Big Service vai só o código aleatório (e, para marcar como
paga, uma chave que só quem cobrou tem). O token da conta fica no cofre. O
dinheiro vai direto de quem paga para quem cobra. Consultas só acontecem com
cobrança aberta, e cada uma entra no registro (P6).

## P10. Ofertas escolhidas no computador
O app pode mostrar ofertas de parceiros (como forma de se manter gratuito), mas:
o catálogo é o mesmo para todos, a escolha de qual oferta mostrar é feita no
computador do usuário com os números do cofre, e nenhum dado financeiro sai para
isso. O link leva só o código da oferta. Toda oferta aparece marcada como paga,
com o motivo de estar ali, e pode ser dispensada para sempre.
