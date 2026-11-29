import { DemoPanel } from './components/DemoPanel'
import { useHashRoute } from './hooks'
import { CampaignDetail } from './pages/CampaignDetail'
import { NewCampaign } from './pages/NewCampaign'
import { PostHistory } from './pages/PostHistory'
import { Posts } from './pages/Posts'

function Page({ route }: { route: string }) {
  let m
  if (route === '/') return <Posts />
  if (route === '/new') return <NewCampaign />
  if ((m = route.match(/^\/campaigns\/(\d+)$/))) return <CampaignDetail key={m[1]} id={Number(m[1])} />
  if ((m = route.match(/^\/posts\/(\d+)$/))) return <PostHistory key={m[1]} postId={Number(m[1])} />
  return (
    <div className="state state--empty">
      <p>Page not found.</p>
      <a href="#/">Back to posts</a>
    </div>
  )
}

export function App() {
  const route = useHashRoute()
  return (
    <>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById('main')?.focus() }}>
        Skip to content
      </a>
      <header className="topbar">
        <a className="brand" href="#/">
          <span className="brand__mark" aria-hidden="true" />
          Campaign Publisher
        </a>
        <nav aria-label="Main">
          <a href="#/" aria-current={route === '/' ? 'page' : undefined}>Posts</a>
          <a href="#/new" aria-current={route === '/new' ? 'page' : undefined}>New campaign</a>
        </nav>
      </header>
      <div className="layout">
        <main id="main" tabIndex={-1}>
          <Page route={route} />
        </main>
        <DemoPanel />
      </div>
    </>
  )
}
