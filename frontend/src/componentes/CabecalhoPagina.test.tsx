// @vitest-environment jsdom
import {cleanup, screen} from '@testing-library/react';
import {afterEach, describe, expect, it} from 'vitest';
import {Button} from '@astryxdesign/core/Button';
import {montarSolto as montar, vemAntes as antes} from '../testes/apoio';
import {AbasProspeccao} from './AbasProspeccao';
import {CabecalhoPagina} from './CabecalhoPagina';

afterEach(cleanup);

describe('CabecalhoPagina', () => {
  it('põe o título num h1 só, com o subtítulo e as ações', () => {
    montar(
      <CabecalhoPagina
        titulo="Vai sair"
        subtitulo="O que os órgãos planejam contratar."
        acoes={<Button label="Ação da página" />}
      />,
    );
    expect(screen.getAllByRole('heading', {level: 1}).map(h => h.textContent)).toEqual(['Vai sair']);
    expect(screen.getByText('O que os órgãos planejam contratar.')).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Ação da página'})).toBeTruthy();
  });

  it('a trilha vem antes do título e as abas, depois do subtítulo', () => {
    montar(
      <CabecalhoPagina
        trilha="trilha de volta"
        titulo="Mercado"
        subtitulo="Indicadores de água por município."
        abas={<AbasProspeccao atual="/mercado" />}
      />,
    );
    const titulo = screen.getByRole('heading', {level: 1});
    const subtitulo = screen.getByText('Indicadores de água por município.');
    const abas = screen.getByRole('navigation');
    expect(antes(screen.getByText('trilha de volta'), titulo)).toBe(true);
    expect(antes(titulo, subtitulo)).toBe(true);
    expect(antes(subtitulo, abas)).toBe(true);
  });

  it('sem título (edital ainda carregando) fica só a trilha, sem h1 vazio', () => {
    montar(<CabecalhoPagina trilha="trilha de volta" subtitulo="não aparece" />);
    expect(screen.getByText('trilha de volta')).toBeTruthy();
    expect(screen.queryByRole('heading')).toBeNull();
    expect(screen.queryByText('não aparece')).toBeNull();
  });
});
