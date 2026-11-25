def search(repository, user, query=None, country=None, category=None):
    results = []
    page = 1
    while True:
        batch = repository.get_visible_policies(user, country=country, category=category,
                                                query=query, page=page, page_size=100)
        for policy in batch['items']:
            version = repository.get_current_policy_version(policy.id, user)
            results.append({'id':policy.id,'title':policy.title,'country':policy.country,
                            'category':policy.category.name,'current_version':version.version_number,
                            'summary':version.summary})
        if len(results) >= batch['total'] or not batch['items']:
            return results
        page += 1
