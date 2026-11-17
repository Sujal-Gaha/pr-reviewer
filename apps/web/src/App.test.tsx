import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { App } from './App'

describe('App Smoke Test', () => {
  it('renders application title', () => {
    render(<App />)
    expect(screen.getByText('AI Pull Request Reviewer')).toBeInTheDocument()
    expect(screen.getByText('New Review')).toBeInTheDocument()
  })
})
