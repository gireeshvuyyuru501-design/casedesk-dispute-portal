const byId = id => document.getElementById(id)
const feedback = message => { byId('feedback').textContent = message }
let activeUser
async function api(path, payload) {
  const options = payload === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
  }
  const response = await fetch('/api/' + path, options)
  const result = await response.json()
  if (!response.ok) throw Error(result.error)
  return result
}
function add(parent, tag, text) {
  const element = document.createElement(tag)
  element.textContent = text
  parent.append(element)
  return element
}
async function refresh() {
  const cases = await api('cases')
  const container = byId('cases')
  container.replaceChildren()
  if (!cases.length) add(container, 'p', 'No cases yet.')
  for (const item of cases) {
    const card = add(container, 'article', '')
    add(card, 'strong', item.owner + ' · ' + item.status.replaceAll('_', ' ')).className = 'status'
    add(card, 'p', item.result.message)
    const evidence = add(card, 'ul', '')
    for (const tx of item.result.evidence) {
      add(evidence, 'li', [tx.reference, tx.merchant, tx.amount, tx.status].join(' · '))
    }
    add(card, 'p', item.result.policy.id + ' · ' + item.result.policy.text)
    add(card, 'h4', 'Audit trail')
    const audit = add(card, 'ul', '')
    for (const [actor, action, timestamp] of item.audit) {
      add(audit, 'li', actor + ' · ' + action.replaceAll('_', ' ') + ' · ' + new Date(timestamp * 1000).toLocaleString())
    }
    if (activeUser === 'reviewer' && item.status === 'awaiting_review') {
      for (const [label, decision] of [['Approve draft', 'approved'], ['Request information', 'needs_information']]) {
        add(card, 'button', label).onclick = () => run(async () => {
          await api('review', {id:item.id, decision})
          await refresh()
          feedback('Decision saved.')
        })
      }
    }
  }
}
async function show(user) {
  activeUser = user
  byId('signin').hidden = Boolean(user)
  byId('desk').hidden = !user
  byId('trace').textContent = ''
  if (user) {
    byId('who').textContent = user === 'reviewer' ? 'Reviewer queue' : 'Member workspace · ' + user
    byId('investigate').hidden = user === 'reviewer'
    await refresh()
  }
}
async function run(operation) {
  feedback('')
  try { await operation() } catch (error) { feedback(error.message) }
}
byId('login').onsubmit = event => {
  event.preventDefault()
  run(async () => {
    const data = Object.fromEntries(new FormData(event.target))
    const user = await api('login', data)
    event.target.reset()
    await show(user.username)
  })
}
byId('logout').onclick = () => run(async () => { await api('logout', {}); await show(null) })
byId('investigate').onclick = () => run(async () => {
  const button = byId('investigate')
  button.disabled = true
  try {
    const result = await api('investigate', {})
    byId('trace').textContent = result.trace.join(' → ')
    await refresh()
  } finally {
    button.disabled = false
  }
})
api('me').then(user => show(user.username)).catch(() => {})
