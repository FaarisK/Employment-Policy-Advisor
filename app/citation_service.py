def citation(source):
    return {key: getattr(source, key) for key in
            ('source_id','policy_id','version','title','excerpt','section')}
