import { api, fmtTime } from '../api'
import { Empty, ErrorState, Loading } from '../components/ui'
import { usePolled } from '../hooks'

export function Posts() {
  const posts = usePolled(api.listPosts)
  return (
    <section aria-labelledby="posts-h">
      <div className="page-head">
        <h1 id="posts-h">Posts</h1>
        <a className="btn btn--primary" href="#/new">
          New campaign
        </a>
      </div>
      {posts.loading && !posts.data ? (
        <Loading what="posts" />
      ) : posts.error && !posts.data ? (
        <ErrorState message={posts.error} onRetry={posts.reload} />
      ) : !posts.data?.length ? (
        <Empty>
          <p>No posts yet. Write one and turn it into a campaign for Instagram and X.</p>
          <a className="btn btn--primary" href="#/new">
            Create your first campaign
          </a>
        </Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">Title</th>
                <th scope="col">Created</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {posts.data.map((p) => (
                <tr key={p.id}>
                  <td className="mono">{p.id}</td>
                  <td>{p.title}</td>
                  <td className="mono muted">{fmtTime(p.created_at)}</td>
                  <td className="right">
                    <a href={`#/posts/${p.id}`}>History</a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
