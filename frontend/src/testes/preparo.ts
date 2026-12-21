// Preparação de todo arquivo de teste (`test.setupFiles` do vite.config.ts): as esperas valem
// até 5 s em vez de 1 s. Com a máquina ocupada, uma página que chega por `lazy()` ou um efeito
// mais lento passava de 1 s e o teste falhava sem defeito nenhum no código.
import {configure} from '@testing-library/react';
import {vi} from 'vitest';

const ESPERA_MS = 5000;

// `findBy...` e `waitFor` do Testing Library.
configure({asyncUtilTimeout: ESPERA_MS});

// `vi.waitFor` não tem configuração global: sem prazo dito na chamada, vale o mesmo de cima.
const esperar = vi.waitFor.bind(vi);
vi.waitFor = ((acao, opcoes) => esperar(acao, opcoes ?? ESPERA_MS)) as typeof vi.waitFor;
